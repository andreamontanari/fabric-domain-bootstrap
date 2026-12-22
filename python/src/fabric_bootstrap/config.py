import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from .capacity import CapacitySetup


class BootstrapError(Exception):
    """A safe, actionable error suitable for CLI output."""


ROLES = {key: key.title() for key in ("admin", "member", "contributor", "viewer")}
DEFAULT_DOMAINS = {
    slug: {"display_name": label, "projects": {"project01": {}}}
    for slug, label in (
        ("sales", "Sales"),
        ("finance", "Finance"),
        ("marketing", "Marketing"),
        ("rnd", "R&D"),
    )
}


def object_keys(value, allowed, context, required=()):
    if not isinstance(value, dict):
        raise BootstrapError(f"{context} must be an object")
    if set(value) - set(allowed) or set(required) - set(value):
        raise BootstrapError(f"{context}: unknown or missing keys")


def guid(value, context):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value
    ):
        raise BootstrapError(f"{context} must be a UUID string")
    return str(UUID(value))


def slug(value, maximum, context):
    if not isinstance(value, str) or not re.fullmatch(rf"[a-z][a-z0-9]{{1,{maximum - 1}}}", value):
        raise BootstrapError(
            f"{context} must be 2-{maximum} lowercase letters/digits, starting letter"
        )
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BootstrapError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except (OSError, ValueError) as exc:
        raise BootstrapError(f"Cannot read valid JSON from {path}") from exc


@dataclass(frozen=True)
class Config:
    tenant_id: str
    capacity_id: str | None
    prefix: str
    owners: list
    domains: dict
    workspaces: dict
    workspace_capacities: dict
    groups: dict
    capacity_setup: "CapacitySetup | None" = None

    @classmethod
    def parse(cls, raw):
        aliases = {"capacities", "capacity_placement", "capacity_provisioning"}
        direct = {"capacity_id", "domain_capacity_ids", "workspace_capacity_ids"}
        required = ("tenant_id", "group_owner_object_ids")
        object_keys(
            raw,
            (
                *required,
                "organization_prefix",
                "domains",
                "workspace_group_ids",
                *aliases,
                *direct,
            ),
            "config",
            required,
        )
        tenant = guid(raw["tenant_id"], "tenant_id")
        if aliases & raw.keys() and direct & raw.keys():
            raise BootstrapError("Do not mix direct capacity GUIDs with capacity aliases")
        capacity = None if aliases & raw.keys() else guid(raw.get("capacity_id"), "capacity_id")
        prefix = slug(raw.get("organization_prefix", "contoso"), 24, "organization_prefix")
        owners = raw["group_owner_object_ids"]
        if not isinstance(owners, list):
            raise BootstrapError("group_owner_object_ids must be a list")
        owners = [guid(owner, "group owner") for owner in owners]
        if len(set(owners)) != len(owners) or len(owners) > 20:
            raise BootstrapError("Supply at most 20 distinct explicit owners")
        domains = raw.get("domains", DEFAULT_DOMAINS)
        if not isinstance(domains, dict) or not domains:
            raise BootstrapError("domains must be a nonempty object")
        labels = {"it": f"{prefix}-IT"}
        workspaces = {
            f"it-{purpose}-{env}": "it"
            for purpose in ("governance", "ingestion")
            for env in ("dev", "prod")
        }
        seen = {"it"}
        for key, domain in domains.items():
            slug(key, 24, "domain slug")
            object_keys(domain, ("display_name", "projects"), key, ("display_name", "projects"))
            label = domain["display_name"]
            if (
                key == "it"
                or not isinstance(label, str)
                or not label.strip()
                or label != label.strip()
                or any(ord(char) < 32 for char in label)
                or len(f"{prefix}-{label}") > 40
                or label.casefold() in seen
            ):
                raise BootstrapError(
                    f"{key}: reserved, duplicate or invalid domain display_name (max 40 including prefix)"
                )
            seen.add(label.casefold())
            labels[key] = f"{prefix}-{label}"
            projects = domain["projects"]
            if not isinstance(projects, dict) or not projects:
                raise BootstrapError(f"{key}: at least one project is required")
            for env in ("dev", "prod"):
                workspaces[f"{key}-global-{env}"] = key
            for project, settings in projects.items():
                slug(project, 32, "project slug")
                if project == "global":
                    raise BootstrapError("Project slug global is reserved")
                object_keys(settings, ("production_enabled",), f"{key}/{project}")
                enabled = settings.get("production_enabled", False)
                if type(enabled) is not bool:
                    raise BootstrapError("production_enabled must be a boolean")
                for env in ("dev", "prod") if enabled else ("dev",):
                    workspaces[f"{key}-{project}-{env}"] = key

        def capacity_overrides(field, topology):
            overrides = raw.get(field, {})
            if not isinstance(overrides, dict) or set(overrides) - set(topology):
                raise BootstrapError(f"{field} must be an object with configured topology keys")
            return {key: guid(value, f"{field}.{key}") for key, value in overrides.items()}

        domain_capacities = capacity_overrides("domain_capacity_ids", labels)
        workspace_capacities = capacity_overrides("workspace_capacity_ids", workspaces)
        effective_capacities = {
            key: workspace_capacities.get(key, domain_capacities.get(domain, capacity))
            for key, domain in workspaces.items()
        }
        overrides = raw.get("workspace_group_ids", {})
        if not isinstance(overrides, dict) or set(overrides) - set(workspaces):
            raise BootstrapError("workspace_group_ids contains unknown workspace keys")
        groups = {}
        for key, supplied in overrides.items():
            object_keys(supplied, ROLES, key, ROLES)
            groups[key] = {role: guid(value, f"{key}/{role}") for role, value in supplied.items()}
            if len(set(groups[key].values())) != 4:
                raise BootstrapError(f"{key}: four distinct group IDs required")
        if len(groups) != len(workspaces) and not owners:
            raise BootstrapError(
                "Explicit group_owner_object_ids required when any groups are created"
            )
        config = cls(
            tenant, capacity, prefix, owners, labels, workspaces, effective_capacities, groups
        )
        if capacity is None:
            from .capacity import CapacitySetup

            setup = CapacitySetup.parse(raw, labels, workspaces)
            return setup.resolve(
                cls(
                    tenant,
                    capacity,
                    prefix,
                    owners,
                    labels,
                    workspaces,
                    effective_capacities,
                    groups,
                    setup,
                ),
                setup.existing,
            )
        return config

    def workspace_name(self, key):
        return f"{self.prefix}-{key}"

    def group_name(self, key, role):
        return f"sg-{self.workspace_name(key)}-{role}"

    def topology(self):
        return {
            "tenant_id": self.tenant_id,
            "capacity_id": self.capacity_id,
            "domains": self.domains,
            "workspaces": {
                key: {
                    "displayName": self.workspace_name(key),
                    "domain": domain,
                    "capacity_id": self.workspace_capacities[key],
                    **(
                        {"capacity_alias": self.capacity_setup.workspace_aliases[key]}
                        if self.capacity_setup
                        else {}
                    ),
                    "groups": {
                        role: self.groups.get(key, {}).get(role, self.group_name(key, role))
                        for role in ROLES
                    },
                }
                for key, domain in self.workspaces.items()
            },
            "counts": {
                "domains": len(self.domains),
                "workspaces": len(self.workspaces),
                "security_groups": len(self.workspaces) * 4,
                "groups_to_create": (len(self.workspaces) - len(self.groups)) * 4,
                "role_assignments": len(self.workspaces) * 4,
            },
        }
