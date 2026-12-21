import json
import os
import socket
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .config import ROLES, BootstrapError, guid, object_keys, read_json


def process_missing(pid):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 87
        kernel.CloseHandle(handle)
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except (PermissionError, OSError):
        pass
    return False


class State:
    def __init__(self, path, config):
        self.path = Path(path).absolute()
        self.data = {
            "schema_version": 1,
            "tenant_id": config.tenant_id,
            "organization_prefix": config.prefix,
            "domains": {},
            "workspaces": {},
            "groups": {},
        }
        if self.path.exists():
            self.data = read_json(self.path)
        object_keys(self.data, self.data_keys(), "state", self.data_keys())
        if type(self.data["schema_version"]) is not int or self.data["schema_version"] != 1:
            raise BootstrapError("Unsupported state schema_version")
        if (
            guid(self.data["tenant_id"], "state tenant") != config.tenant_id
            or self.data["organization_prefix"] != config.prefix
        ):
            raise BootstrapError(
                "State tenant/prefix binding conflict; review inventory, do not overwrite"
            )
        desired = {
            "domains": set(config.domains),
            "workspaces": set(config.workspaces),
            "groups": {f"{key}/{role}" for key in config.workspaces for role in ROLES},
        }
        for kind, keys in desired.items():
            entries = self.data[kind]
            if not isinstance(entries, dict) or set(entries) - keys:
                raise BootstrapError(
                    f"State-only {kind} keys require manual review; no pruning performed"
                )
            ids = []
            for key, record in entries.items():
                object_keys(
                    record,
                    ("id", "display_name", "mode"),
                    f"state {kind}/{key}",
                    ("id", "display_name", "mode"),
                )
                ids.append(guid(record["id"], "state resource ID"))
                if not isinstance(record["display_name"], str) or not record["display_name"]:
                    raise BootstrapError("Invalid state display_name")
                if record["mode"] not in ("managed", "reused"):
                    raise BootstrapError("Invalid state resource mode")
            if kind != "groups" and len(set(ids)) != len(ids):
                raise BootstrapError(f"Duplicate {kind} IDs in state")
            if kind == "groups":
                for workspace in config.workspaces:
                    workspace_ids = [
                        record["id"].lower()
                        for key, record in entries.items()
                        if key.startswith(workspace + "/")
                    ]
                    if len(workspace_ids) != len(set(workspace_ids)):
                        raise BootstrapError(f"{workspace}: duplicate group IDs in state")

    @staticmethod
    def data_keys():
        return (
            "schema_version",
            "tenant_id",
            "organization_prefix",
            "domains",
            "workspaces",
            "groups",
        )

    @contextmanager
    def lock(self):
        path = self.path.with_name(self.path.name + ".lock")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                info = read_json(path)
                if not isinstance(info, dict):
                    raise BootstrapError("Invalid lock metadata")
                pid = info.get("pid")
                owner = f"host {info.get('hostname')}, PID {pid}, created {info.get('created_at')}"
                stale = ""
                if (
                    info.get("hostname") == socket.gethostname()
                    and type(pid) is int
                    and pid > 0
                    and process_missing(pid)
                ):
                    stale = " Owner process no longer exists (stale lock)."
            except BootstrapError:
                owner, stale = "unreadable lock", ""
            raise BootstrapError(
                f"Apply lock exists: {path} ({owner}).{stale} "
                "Remove it manually ONLY after confirming no deployment is running."
            ) from None
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "pid": os.getpid(),
                        "hostname": socket.gethostname(),
                        "created_at": datetime.now(UTC).isoformat(),
                    },
                    handle,
                )
                handle.flush()
                os.fsync(handle.fileno())
            yield
        finally:
            path.unlink()

    def save(self):
        staging = self.path.with_name(self.path.name + "." + uuid4().hex + ".new")
        try:
            fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self.data, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            for attempt in range(6):
                try:
                    os.replace(staging, self.path)
                    break
                except PermissionError:
                    # Windows indexers/virus scanners can briefly hold the destination open.
                    if attempt == 5:
                        raise
                    time.sleep(0.05 * 2**attempt)
        except OSError:
            raise BootstrapError(
                "CRITICAL: checkpoint failed. Stop; recover IDs from the action output, "
                "verify service objects and use explicit adoption. Do not retry blindly."
            ) from None
        finally:
            if staging.exists():
                staging.unlink()

    def record(self, kind, key, obj, mode="managed"):
        self.data[kind][key] = {
            "id": guid(obj.get("id"), f"{kind}/{key} response ID"),
            "display_name": obj["displayName"],
            "mode": mode,
        }
        self.save()
