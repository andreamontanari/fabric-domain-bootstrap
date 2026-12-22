import hashlib
import json
import time

from .config import ROLES, BootstrapError, guid
from .http import ApiError


class Reconciler:
    """Resolve and preflight the complete desired graph before any mutation."""

    def __init__(self, config, state, client, adopt=False, emit=None):
        self.config, self.state, self.client = config, state, client
        self.adopt = adopt
        self.emit = emit or (lambda text: print(text, flush=True))
        self.actions = []
        self.resources = {}
        self.list_cache = {}

    def action(self, action, kind, key, obj, **kwargs):
        self.actions.append({"action": action, "kind": kind, "key": key, "object": obj, **kwargs})

    def get(self, service, path, context):
        try:
            return self.client.request(service, "GET", path)
        except ApiError as exc:
            if exc.status == 404:
                raise BootstrapError(
                    f"{context}: saved/supplied ID missing or stale; review state"
                ) from exc
            raise

    def resolve(self, kind, key, name, supplied=None):
        service, path = (
            ("graph", "/groups")
            if kind == "groups"
            else ("fabric", "/admin/domains" if kind == "domains" else "/workspaces")
        )
        saved = self.state.data[kind].get(key)
        if supplied and saved and (saved["id"].lower() != supplied or saved["mode"] != "reused"):
            raise BootstrapError(
                f"{key}: supplied group differs from saved ownership/ID; review state"
            )
        if not supplied and saved and saved["mode"] == "reused":
            raise BootstrapError(f"{key}: removing explicit group reuse requires manual review")
        object_id = supplied or (saved["id"] if saved else None)
        if object_id:
            suffix = "?$select=id,displayName,securityEnabled" if kind == "groups" else ""
            obj = self.get(service, f"{path}/{object_id}{suffix}", key)
            if guid(obj.get("id"), "response ID") != object_id.lower():
                raise BootstrapError(f"{key}: response ID mismatch")
            expected = saved["display_name"] if supplied and saved else name
            if not supplied and saved and saved["display_name"] != name:
                raise BootstrapError(
                    f"{key}: configured name differs from saved state; review rename"
                )
            if (not supplied or saved) and obj.get("displayName") != expected:
                raise BootstrapError(f"{key}: saved ID has unexpected display name; review state")
            action = "reuse"
        else:
            if kind == "groups":
                candidates = self.client.items(
                    service,
                    path,
                    params={
                        "$filter": "displayName eq '" + name.replace("'", "''") + "'",
                        "$select": "id,displayName,securityEnabled",
                    },
                )
            else:
                if kind not in self.list_cache:
                    self.list_cache[kind] = self.client.items(
                        service, path, "domains" if kind == "domains" else "value"
                    )
                candidates = self.list_cache[kind]
            matches = [
                item
                for item in candidates
                if isinstance(item.get("displayName"), str)
                and item["displayName"].casefold() == name.casefold()
            ]
            if len(matches) > 1:
                raise BootstrapError(f"{key}: ambiguous existing display name")
            if matches:
                if not self.adopt:
                    raise BootstrapError(
                        f"{key}: existing name conflict; review and use --adopt-existing"
                    )
                obj = self.get(service, f"{path}/{guid(matches[0].get('id'), 'existing ID')}", key)
                if obj.get("displayName") != name:
                    raise BootstrapError(f"{key}: adoption requires exact expected display name")
                action = "adopt"
            else:
                obj, action = {"displayName": name}, "create"
        if kind == "groups" and "id" in obj and obj.get("securityEnabled") is not True:
            raise BootstrapError(f"{key}: group must be securityEnabled")
        if action != "create":
            guid(obj.get("id"), f"{key} response ID")
            if not isinstance(obj.get("displayName"), str) or not obj["displayName"]:
                raise BootstrapError(f"{key}: missing displayName in service response")
        if kind == "domains" and obj.get("parentDomainId"):
            raise BootstrapError(f"{key}: existing domain is a subdomain; refusing adoption/reuse")
        self.resources[(kind, key)] = obj
        self.action(
            action,
            kind,
            key,
            obj,
            service=service,
            path=path,
            mode="reused" if supplied else "managed",
            checkpoint=not saved,
        )
        return obj

    def plan(self):
        cfg = self.config
        for capacity_id in sorted(set(cfg.workspace_capacities.values()) - {None}):
            try:
                capacity = self.client.request("fabric", "GET", f"/capacities/{capacity_id}")
            except ApiError as exc:
                raise BootstrapError(f"Target Fabric capacity {capacity_id}: {exc}") from exc
            if guid(capacity.get("id"), "Fabric capacity response ID") != capacity_id:
                raise BootstrapError(f"Target Fabric capacity {capacity_id}: response ID mismatch")
            if capacity.get("state") != "Active":
                raise BootstrapError(f"Target Fabric capacity {capacity_id} must be Active")

        domains = {key: self.resolve("domains", key, name) for key, name in cfg.domains.items()}
        for key, domain in cfg.workspaces.items():
            workspace = self.resolve("workspaces", key, cfg.workspace_name(key))
            capacity_id = cfg.workspace_capacities[key]
            current_capacity_id = workspace.get("capacityId")
            if "id" in workspace and (
                capacity_id is None or (current_capacity_id or "").lower() != capacity_id
            ):
                self.action(
                    "pending" if capacity_id is None else "update",
                    "capacity",
                    key,
                    workspace,
                    from_capacity_id=current_capacity_id,
                )
            if (
                "id" in workspace
                and (workspace.get("domainId") or "").lower()
                != (domains[domain].get("id") or "").lower()
            ):
                self.action("update", "domain_assignment", key, workspace, domain=domains[domain])
            # New workspaces are created directly on the desired capacity and domain.
            workspace["_domain"] = domains[domain]
            assignments = (
                self.client.items("fabric", f"/workspaces/{workspace['id']}/roleAssignments")
                if "id" in workspace
                else []
            )
            for role, api_role in ROLES.items():
                supplied = cfg.groups.get(key, {}).get(role)
                group = self.resolve("groups", f"{key}/{role}", cfg.group_name(key, role), supplied)
                matches = [
                    item
                    for item in assignments
                    if group.get("id")
                    and item.get("principal", {}).get("id", "").lower() == group["id"].lower()
                ]
                if len(matches) > 1:
                    raise BootstrapError(
                        f"{key}/{role}: multiple ACLs for desired principal; review"
                    )
                if matches and matches[0].get("principal", {}).get("type") != "Group":
                    raise BootstrapError(f"{key}/{role}: assignment principal is not Group")
                action = (
                    "create"
                    if not matches
                    else ("reuse" if matches[0].get("role") == api_role else "update")
                )
                assignment_id = (
                    guid(matches[0].get("id"), "role assignment ID") if matches else None
                )
                self.action(
                    action,
                    "role_assignment",
                    f"{key}/{role}",
                    workspace,
                    group=group,
                    role=api_role,
                    assignment_id=assignment_id,
                )
        return self.report()

    def report(self):
        return [
            {
                "action": item["action"],
                "kind": item["kind"],
                "key": item["key"],
                "id": item["object"].get("id"),
                **(
                    {"capacity_id": self.config.workspace_capacities[item["key"]]}
                    if item["kind"] in ("workspaces", "capacity")
                    else {}
                ),
                **(
                    {"capacity_alias": self.config.capacity_setup.workspace_aliases[item["key"]]}
                    if self.config.capacity_setup and item["kind"] in ("capacity", "workspaces")
                    else {}
                ),
                **(
                    {"from_capacity_id": item["from_capacity_id"]}
                    if item["kind"] == "capacity"
                    else {}
                ),
                **(
                    {"principal_id": item["group"].get("id"), "role": item["role"]}
                    if item["kind"] == "role_assignment"
                    else {}
                ),
            }
            for item in self.actions
        ]

    def execute(self):
        cfg = self.config
        if None in cfg.workspace_capacities.values():
            raise BootstrapError("Resolve every capacity before applying workspace changes")
        for item in self.actions:
            kind, action, obj = item["kind"], item["action"], item["object"]
            if kind in ("domains", "workspaces", "groups"):
                if action == "create":
                    body = {"displayName": obj["displayName"]}
                    if kind == "workspaces":
                        capacity_id = cfg.workspace_capacities[item["key"]]
                        body.update(capacityId=capacity_id, domainId=obj["_domain"]["id"])
                    if kind == "groups":
                        name = obj["displayName"]
                        nickname = name[:47] + "-" + hashlib.sha256(name.encode()).hexdigest()[:16]
                        body.update(
                            securityEnabled=True,
                            mailEnabled=False,
                            groupTypes=[],
                            mailNickname=nickname,
                            **{
                                "owners@odata.bind": [
                                    f"https://graph.microsoft.com/v1.0/directoryObjects/{owner}"
                                    for owner in cfg.owners
                                ]
                            },
                        )
                    created = self.client.request(item["service"], "POST", item["path"], body)
                    resource_id = guid(created.get("id"), f"{kind} create response ID")
                    obj["id"] = resource_id
                    # Emit recoverable identifiers before touching disk.
                    try:
                        self.emit(
                            json.dumps({"created": kind, "key": item["key"], "id": resource_id})
                        )
                    finally:
                        self.state.record(kind, item["key"], obj, item["mode"])
                    if kind == "workspaces":
                        self.wait_workspace(obj["id"], "capacityId", capacity_id)
                        self.wait_workspace(obj["id"], "domainId", obj["_domain"]["id"])
                elif item["checkpoint"]:
                    self.state.record(kind, item["key"], obj, item["mode"])
            elif kind == "capacity":
                capacity_id = cfg.workspace_capacities[item["key"]]
                self.client.request(
                    "fabric",
                    "POST",
                    f"/workspaces/{obj['id']}/assignToCapacity",
                    {"capacityId": capacity_id},
                )
                self.wait_workspace(obj["id"], "capacityId", capacity_id)
            elif kind == "domain_assignment":
                self.client.request(
                    "fabric",
                    "POST",
                    f"/admin/domains/{item['domain']['id']}/assignWorkspaces",
                    {"workspacesIds": [obj["id"]]},
                )
                self.wait_workspace(obj["id"], "domainId", item["domain"]["id"])
            elif kind == "role_assignment" and action != "reuse":
                path = f"/workspaces/{obj['id']}/roleAssignments"
                body = {"role": item["role"]}
                if action == "update":
                    path += f"/{item['assignment_id']}"
                else:
                    # Re-read immediately before POST, including after interrupted runs.
                    matches = [
                        entry
                        for entry in self.client.items("fabric", path)
                        if entry.get("principal", {}).get("id", "").lower()
                        == item["group"]["id"].lower()
                    ]
                    if len(matches) > 1:
                        raise BootstrapError("Ambiguous role assignments; stop for manual review")
                    if matches:
                        assignment = matches[0]
                        if assignment.get("principal", {}).get("type") != "Group":
                            raise BootstrapError("Unexpected principal type in existing assignment")
                        if assignment.get("role") == item["role"]:
                            continue
                        path += "/" + guid(assignment.get("id"), "assignment ID")
                        action = "update"
                    else:
                        body["principal"] = {"id": item["group"]["id"], "type": "Group"}
                self.client.request("fabric", "PATCH" if action == "update" else "POST", path, body)
        return self.report()

    def wait_workspace(self, workspace_id, field, expected):
        for _ in range(30):
            obj = self.client.request("fabric", "GET", f"/workspaces/{workspace_id}")
            if (obj.get(field) or "").lower() == expected.lower():
                return
            time.sleep(2)
        raise BootstrapError(
            f"{workspace_id}: {field} assignment not yet confirmed; review then rerun"
        )
