import os
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from .config import BootstrapError, guid

BASES = {
    "arm": "https://management.azure.com",
    "fabric": "https://api.fabric.microsoft.com/v1",
    "graph": "https://graph.microsoft.com/v1.0",
}


def credential_for(kind, tenant):
    from azure.identity import AzureCliCredential, WorkloadIdentityCredential

    if kind == "azure-cli":
        return AzureCliCredential(tenant_id=tenant)
    if os.environ.get("AZURE_TENANT_ID", "").lower() != tenant:
        raise BootstrapError("AZURE_TENANT_ID must match config tenant_id")
    client = guid(os.environ.get("AZURE_CLIENT_ID"), "AZURE_CLIENT_ID")
    token_file = os.environ.get("AZURE_FEDERATED_TOKEN_FILE")
    if not token_file:
        raise BootstrapError("AZURE_FEDERATED_TOKEN_FILE is required")
    return WorkloadIdentityCredential(
        tenant_id=tenant, client_id=client, token_file_path=token_file
    )


class ApiError(BootstrapError):
    def __init__(self, method, status, code=""):
        recovery = (
            " POST was not replayed. Verify the service for successful creation; "
            "rerun with --adopt-existing only after reviewing any unrecorded objects."
            if method == "POST"
            else (
                " PUT was not replayed. Check the Azure resource and rerun with the same configuration."
                if method == "PUT"
                else ""
            )
        )
        super().__init__(
            f"{method} failed (HTTP {status}, code {code or 'unavailable'}).{recovery}"
        )
        self.status = status
        self.code = code


class RestClient:
    def __init__(self, credential, session=None, sleep=time.sleep):
        if session is None:
            import requests

            session = requests.Session()
        self.session = session
        self.credential = credential
        self.sleep = sleep

    @staticmethod
    def safe_url(service, path):
        base = BASES[service]
        url = path if "://" in path else base + "/" + path.lstrip("/")
        parts, expected = urlsplit(url), urlsplit(base)
        if (
            parts.scheme != "https"
            or parts.netloc != expected.netloc
            or parts.username
            or parts.password
            or parts.fragment
            or not parts.path.startswith(expected.path + "/")
        ):
            raise BootstrapError("Refusing untrusted service URL")
        return url

    @staticmethod
    def retry_delay(response, attempt):
        value = response.headers.get("Retry-After")
        if value:
            try:
                delay = float(value)
            except ValueError:
                try:
                    delay = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
                except (TypeError, ValueError, OverflowError):
                    delay = 2**attempt
            if delay > 120:
                raise BootstrapError("Retry-After exceeds 120s; wait as directed, then rerun")
            return max(0, delay)
        return 2**attempt

    def request(self, service, method, path, body=None, params=None):
        import requests
        from azure.core.exceptions import AzureError

        url = self.safe_url(service, path)
        for attempt in range(4):
            try:
                base = BASES[service]
                scope = (base if service == "arm" else base.rsplit("/", 1)[0]) + "/.default"
                token = self.credential.get_token(scope).token
            except AzureError:
                raise BootstrapError(
                    "Authentication failed; check tenant login and selected credential"
                ) from None
            try:
                response = self.session.request(
                    method,
                    url,
                    json=body,
                    params=params,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    timeout=(10, 60),
                    allow_redirects=False,
                )
            except requests.RequestException:
                if method in ("GET", "PATCH") and attempt < 3:
                    self.sleep(2**attempt)
                    continue
                raise ApiError(method, "transport-error") from None
            status = response.status_code
            # Retry a definitive throttle, but never replay a write after an ambiguous failure.
            if attempt < 3 and (status == 429 or (method in ("GET", "PATCH") and status >= 500)):
                self.sleep(self.retry_delay(response, attempt))
                continue
            if status < 200 or status >= 300:
                code = ""
                try:
                    data = response.json()
                    candidate = data.get("errorCode") or data.get("error", {}).get("code", "")
                    if isinstance(candidate, str) and re.fullmatch(
                        r"[A-Za-z0-9_.-]{1,100}", candidate
                    ):
                        code = candidate
                except (ValueError, AttributeError, TypeError):
                    pass
                raise ApiError(method, status, code)
            if status == 204 or not response.content:
                return {}
            try:
                data = response.json()
                if not isinstance(data, dict):
                    raise TypeError("Expected a JSON object")
                return data
            except (TypeError, ValueError):
                raise BootstrapError(
                    f"{method} returned invalid JSON; inspect service before retrying or adopting"
                ) from None
        raise AssertionError("unreachable")

    def items(self, service, path, collection="value", params=None):
        result, visited = [], set()
        while path:
            url = self.safe_url(service, path)
            if url in visited or len(visited) >= 10000:
                raise BootstrapError("Pagination loop or excessive page count")
            visited.add(url)
            page = self.request(service, "GET", path, params=params)
            values = page.get(collection)
            if not isinstance(values, list) or not all(isinstance(item, dict) for item in values):
                raise BootstrapError("Invalid collection response")
            result.extend(values)
            path = page.get("@odata.nextLink") or page.get("continuationUri")
            params = None
            if path and not isinstance(path, str):
                raise BootstrapError("Invalid continuation URL")
            if not path and page.get("continuationToken"):
                raise BootstrapError(
                    "Continuation token without URI; refusing incomplete inventory"
                )
        return result
