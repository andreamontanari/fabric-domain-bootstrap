import re
import time
from dataclasses import dataclass, replace
from urllib.parse import quote

from .config import BootstrapError, guid, object_keys
from .http import ApiError

CREATE_FIELDS = ("name", "region", "sku", "admins", "tags")
SCOPE_FIELDS = ("subscription_id", "resource_group_name", "deployment_id")
OWNER_TAG = "fabric-bootstrap-deployment"
API = "?api-version=2023-11-01"
SKUS = {
    "F2",
    "F4",
    "F8",
    "F16",
    "F32",
    "F64",
    "F128",
    "F256",
    "F512",
    "F1024",
    "F2048",
    "F4096",
    "F8192",
}


@dataclass(frozen=True)
class CapacitySetup:
    default: str
    workspace_aliases: dict[str, str]
    existing: dict[str, str]
    creates: dict
    scope: dict

    @classmethod
    def parse(cls, raw, domains, workspaces):
        catalog = raw.get("capacities")
        if not isinstance(catalog, dict) or not catalog:
            raise BootstrapError("capacities must be a nonempty object")
        existing, creates, names = {}, {}, set()
        for alias, entry in catalog.items():
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", alias):
                raise BootstrapError(f"Invalid capacity alias: {alias}")
            object_keys(entry, ("existing_id", "create"), f"capacity {alias}")
            if set(entry) == {"existing_id"}:
                existing[alias] = guid(entry["existing_id"], f"{alias}.existing_id")
            elif set(entry) == {"create"}:
                spec = entry["create"]
                object_keys(spec, CREATE_FIELDS, f"{alias}.create", CREATE_FIELDS[:-1])
                name, region, sku, admins = (spec[key] for key in CREATE_FIELDS[:-1])
                if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9]{2,62}", name):
                    raise BootstrapError(f"{alias}: invalid Azure Fabric capacity name")
                if name in names:
                    raise BootstrapError(f"{alias}: duplicate Azure Fabric capacity name")
                names.add(name)
                if not isinstance(region, str) or not re.fullmatch(r"[a-z][a-z0-9]+", region):
                    raise BootstrapError(f"{alias}: use the Azure region code, e.g. westeurope")
                if not isinstance(sku, str) or sku not in SKUS:
                    raise BootstrapError(f"{alias}: use a supported paid Fabric F SKU")
                if (
                    not isinstance(admins, list)
                    or not admins
                    or not all(
                        isinstance(admin, str) and admin and admin.strip() == admin
                        for admin in admins
                    )
                    or len({admin.lower() for admin in admins}) != len(admins)
                ):
                    raise BootstrapError(f"{alias}: supply distinct, nonempty capacity admins")
                tags = spec.get("tags", {})
                if (
                    not isinstance(tags, dict)
                    or not all(
                        key and key.lower() != OWNER_TAG and isinstance(value, str)
                        for key, value in tags.items()
                    )
                    or len({key.lower() for key in tags}) != len(tags)
                ):
                    raise BootstrapError(f"{alias}: invalid or reserved capacity tags")
                creates[alias] = spec
            else:
                raise BootstrapError(f"{alias}: supply exactly one of existing_id or create")

        placement = raw.get("capacity_placement")
        object_keys(
            placement, ("default", "domains", "workspaces"), "capacity_placement", ("default",)
        )

        def check_alias(alias):
            if not isinstance(alias, str) or alias not in catalog:
                raise BootstrapError("capacity_placement refers to an unknown alias")
            return alias

        def overrides(field, topology):
            value = placement.get(field, {})
            if not isinstance(value, dict) or set(value) - set(topology):
                raise BootstrapError(f"capacity_placement.{field} contains unknown topology keys")
            return {key: check_alias(alias) for key, alias in value.items()}

        default = check_alias(placement["default"])
        domain_map = overrides("domains", domains)
        workspace_map = overrides("workspaces", workspaces)
        effective = {
            key: workspace_map.get(key, domain_map.get(domain, default))
            for key, domain in workspaces.items()
        }
        if unused := sorted(set(creates) - set(effective.values())):
            raise BootstrapError(
                f"New capacity aliases have no effective workspace: {', '.join(unused)}"
            )

        scope = raw.get("capacity_provisioning", {})
        object_keys(scope, SCOPE_FIELDS, "capacity_provisioning", SCOPE_FIELDS if creates else ())
        if creates:
            group = scope["resource_group_name"]
            if (
                not isinstance(group, str)
                or not re.fullmatch(r"[a-zA-Z0-9_().-]{1,90}", group)
                or group.endswith(".")
            ):
                raise BootstrapError("Invalid Azure resource group name")
            scope = {
                **scope,
                "subscription_id": guid(scope["subscription_id"], "subscription_id"),
                "deployment_id": guid(scope["deployment_id"], "deployment_id"),
            }
        elif "capacity_provisioning" in raw:
            raise BootstrapError("Omit capacity_provisioning when no capacity needs creation")
        return cls(default, effective, existing, creates, scope)

    def resolve(self, config, ids):
        return replace(
            config,
            capacity_id=ids.get(self.default),
            workspace_capacities={
                key: ids.get(alias) for key, alias in self.workspace_aliases.items()
            },
        )


class CapacityProvisioner:
    def __init__(self, setup, client, tenant_id, sleep=time.sleep, attempts=60):
        self.setup, self.client, self.tenant_id = setup, client, tenant_id
        self.sleep, self.attempts = sleep, attempts

    def resource_id(self, spec):
        scope = self.setup.scope
        return (
            f"/subscriptions/{scope['subscription_id']}/resourceGroups/"
            f"{quote(scope['resource_group_name'], safe='()_.-')}/providers/"
            f"Microsoft.Fabric/capacities/{spec['name']}"
        )

    def lookup(self, spec):
        try:
            return self.client.request("arm", "GET", self.resource_id(spec) + API)
        except ApiError as exc:
            if exc.status != 404 or exc.code != "ResourceNotFound":
                raise
            return None

    def check_owned(self, alias, spec, obj):
        tags = {key.lower(): value for key, value in (obj.get("tags") or {}).items()}
        if tags.get(OWNER_TAG) != self.setup.scope["deployment_id"]:
            raise BootstrapError(
                f"{alias}: Azure capacity already exists and is not owned by this deployment"
            )
        expected_tags = {key.lower(): value for key, value in spec.get("tags", {}).items()}
        actual_admins = obj.get("properties", {}).get("administration", {}).get("members", [])
        if (
            obj.get("location") != spec["region"]
            or obj.get("sku", {}).get("name") != spec["sku"]
            or {admin.casefold() for admin in actual_admins}
            != {admin.casefold() for admin in spec["admins"]}
            or any(tags.get(key) != value for key, value in expected_tags.items())
        ):
            raise BootstrapError(
                f"{alias}: Azure capacity drift; resizing or updating is not supported"
            )
        if obj.get("properties", {}).get("provisioningState") in {"Failed", "Canceled"}:
            raise BootstrapError(
                f"{alias}: capacity provisioning failed; inspect the Azure resource"
            )

    def fabric_ids(self, desired):
        result = {}
        if not desired:
            return result
        matches = {}
        for entry in self.client.items("fabric", "/capacities"):
            arm_id = entry.get("azureResourceId")
            if isinstance(arm_id, str):
                matches.setdefault(arm_id.casefold(), []).append(entry)
        for alias, arm_id in desired.items():
            candidates = matches.get(arm_id.casefold(), [])
            if len(candidates) > 1:
                raise BootstrapError(
                    f"{alias}: multiple Fabric capacities report the same Azure ID"
                )
            if candidates and candidates[0].get("state") == "Active":
                result[alias] = guid(candidates[0].get("id"), f"{alias} Fabric capacity")
        return result

    def plan(self):
        actions, ready = [], {}
        if self.setup.creates:
            sub = self.setup.scope["subscription_id"]
            subscription = self.client.request(
                "arm", "GET", f"/subscriptions/{sub}?api-version=2022-12-01"
            )
            if guid(subscription.get("tenantId"), "Azure subscription tenant") != self.tenant_id:
                raise BootstrapError("Azure subscription and Fabric tenant must match")
        for alias, spec in sorted(self.setup.creates.items()):
            obj = self.lookup(spec)
            arm_id = self.resource_id(spec)
            if obj is not None:
                self.check_owned(alias, spec, obj)
                if obj.get("properties", {}).get("provisioningState") == "Succeeded":
                    ready[alias] = arm_id
            actions.append(
                {
                    "alias": alias,
                    "action": "create" if obj is None else "reuse",
                    "arm_id": arm_id,
                    "region": spec["region"],
                    "sku": spec["sku"],
                }
            )
        return actions, self.setup.existing | self.fabric_ids(ready)

    def apply(self, actions):
        desired = {}
        for action in actions:
            alias = action["alias"]
            spec = self.setup.creates[alias]
            arm_id = action["arm_id"]
            current = self.lookup(spec)
            if current is None:
                if action["action"] != "create":
                    raise BootstrapError(f"{alias}: capacity disappeared after plan; rerun plan")
                self.client.request(
                    "arm",
                    "PUT",
                    arm_id + API,
                    {
                        "location": spec["region"],
                        "sku": {"name": spec["sku"], "tier": "Fabric"},
                        "properties": {"administration": {"members": spec["admins"]}},
                        "tags": spec.get("tags", {})
                        | {OWNER_TAG: self.setup.scope["deployment_id"]},
                    },
                )
            else:
                self.check_owned(alias, spec, current)
            desired[alias] = arm_id

        pending = set(desired)
        resolved = dict(self.setup.existing)
        for attempt in range(self.attempts):
            ready = {}
            for alias in sorted(pending):
                spec = self.setup.creates[alias]
                obj = self.lookup(spec)
                if obj is not None:
                    self.check_owned(alias, spec, obj)
                    if obj.get("properties", {}).get("provisioningState") == "Succeeded":
                        ready[alias] = desired[alias]
            new_ids = self.fabric_ids(ready)
            resolved.update(new_ids)
            pending -= new_ids.keys()
            if not pending:
                return resolved
            if attempt + 1 < self.attempts:
                self.sleep(15)
        raise BootstrapError(
            f"Capacities not active or visible: {', '.join(sorted(pending))}. "
            "Inspect Azure/Fabric and rerun with the same configuration."
        )
