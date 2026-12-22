import copy
import io
import json
import shutil
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from azure.core.exceptions import ClientAuthenticationError

from fabric_bootstrap.cli import main
from fabric_bootstrap.config import BootstrapError, Config, read_json
from fabric_bootstrap.http import ApiError, RestClient, credential_for
from fabric_bootstrap.reconcile import Reconciler
from fabric_bootstrap.state import State

ROOT = Path(__file__).resolve().parents[1]
TENANT = "11111111-1111-4111-8111-111111111111"
CAPACITY = "22222222-2222-4222-8222-222222222222"
OWNER = "33333333-3333-4333-8333-333333333333"
DOMAIN_CAPACITY = "44444444-4444-4444-8444-444444444444"
WORKSPACE_CAPACITY = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def raw_config():
    return {"tenant_id": TENANT, "capacity_id": CAPACITY, "group_owner_object_ids": [OWNER]}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.directory = ROOT / ".test-runs" / uuid4().hex
        self.directory.mkdir(parents=True)
        self.path = self.directory / "state.json"

    def tearDown(self):
        shutil.rmtree(self.directory)
        parent = self.directory.parent
        if parent.exists() and not any(parent.iterdir()):
            parent.rmdir()


class ConfigTests(Fixture):
    def test_default_and_optional_production(self):
        config = Config.parse(raw_config())
        self.assertEqual(
            config.topology()["counts"],
            {
                "domains": 5,
                "workspaces": 16,
                "security_groups": 64,
                "groups_to_create": 64,
                "role_assignments": 64,
            },
        )
        raw = raw_config()
        raw["domains"] = {
            "sales": {
                "display_name": "Sales",
                "projects": {"project01": {"production_enabled": True}},
            }
        }
        config = Config.parse(raw)
        self.assertIn("sales-project01-prod", config.workspaces)
        self.assertEqual(config.domains["it"], "contoso-IT")
        self.assertEqual(
            config.group_name("sales-global-dev", "admin"), "sg-contoso-sales-global-dev-admin"
        )

    def test_invalid_inputs(self):
        invalid = [
            {"organization_prefix": None},
            {"organization_prefix": "A"},
            {"capacity_id": "not-a-guid"},
            {"domain_capacity_ids": None},
            {"domain_capacity_ids": {"unknown": CAPACITY}},
            {"domain_capacity_ids": {"sales": "/subscriptions/not-a-fabric-guid"}},
            {"workspace_capacity_ids": {"it-governance-dev": None}},
            {"workspace_capacity_ids": {"sales-project01-prod": CAPACITY}},
            {"tenant_id": 1},
            {"unknown": True},
            {"group_owner_object_ids": []},
            {"domains": {}},
            {"domains": None},
            {"workspace_group_ids": {"unknown": {}}},
            {"workspace_group_ids": {"sales-global-dev": {"admin": OWNER}}},
            {
                "workspace_group_ids": {
                    "sales-global-dev": dict.fromkeys(
                        ("admin", "member", "contributor", "viewer"), OWNER
                    )
                }
            },
            {"domains": {"it": {"display_name": "Other", "projects": {"p1": {}}}}},
            {"domains": {"xx": {"display_name": "IT", "projects": {"p1": {}}}}},
            {"domains": {"xx": {"display_name": "a" * 40, "projects": {"p1": {}}}}},
            {"domains": {"xx": {"display_name": "X", "projects": {"global": {}}}}},
            {
                "domains": {
                    "xx": {"display_name": "X", "projects": {"p1": {"production_enabled": "false"}}}
                }
            },
            {"domains": {"xx": {"display_name": "X", "projects": {"p1": None}}}},
            {"domains": {"xx": {"display_name": "X", "projects": {"p1": {"unknown": 1}}}}},
            {
                "domains": {
                    "xx": {"display_name": "X", "projects": {"p1": {}}},
                    "yy": {"display_name": "x", "projects": {"p1": {}}},
                }
            },
        ]
        for update in invalid:
            with self.subTest(update=update), self.assertRaises(BootstrapError):
                Config.parse(raw_config() | update)

    def test_all_reuse_allows_empty_owners_and_rejects_null(self):
        raw = raw_config()
        config = Config.parse(raw)
        raw["workspace_group_ids"] = {
            key: {role: str(uuid4()) for role in ("admin", "member", "contributor", "viewer")}
            for key in config.workspaces
        }
        raw["group_owner_object_ids"] = []
        self.assertFalse(Config.parse(raw).owners)
        raw["workspace_group_ids"]["sales-global-dev"]["admin"] = None
        with self.assertRaises(BootstrapError):
            Config.parse(raw)

    def test_validate_is_offline_and_does_not_read_or_write_state(self):
        config_path = self.directory / "config.json"
        config_path.write_text(json.dumps(raw_config()), encoding="utf-8")
        self.path.write_text("corrupt", encoding="utf-8")
        with (
            patch("fabric_bootstrap.http.credential_for", side_effect=AssertionError),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(
                main(["validate", "--config", str(config_path), "--state-file", str(self.path)]), 0
            )
        self.assertEqual(json.loads(output.getvalue())["counts"]["workspaces"], 16)
        self.assertEqual(self.path.read_text(), "corrupt")
        self.assertFalse(self.path.with_suffix(".json.lock").exists())

    def test_duplicate_json_keys(self):
        self.path.write_text('{"tenant_id": 1, "tenant_id": 2}', encoding="utf-8")
        with self.assertRaises(BootstrapError):
            read_json(self.path)


class FakeClient:
    def __init__(self):
        self.domains, self.workspaces, self.groups, self.assignments = {}, {}, {}, {}
        self.capacities = dict.fromkeys((CAPACITY, DOMAIN_CAPACITY, WORKSPACE_CAPACITY), "Active")
        self.calls = []
        self.fail_at = None
        self.posts = 0

    def items(self, service, path, collection="value", params=None):
        self.calls.append(("GET", service, path))
        if path == "/admin/domains":
            return copy.deepcopy(list(self.domains.values()))
        if path == "/workspaces":
            return copy.deepcopy(list(self.workspaces.values()))
        if path == "/groups":
            name = params["$filter"][16:-1].replace("''", "'")
            return [
                copy.deepcopy(obj) for obj in self.groups.values() if obj["displayName"] == name
            ]
        workspace = path.split("/")[2]
        return copy.deepcopy(self.assignments.get(workspace, []))

    def request(self, service, method, path, body=None, params=None):
        self.calls.append((method, service, path, copy.deepcopy(body)))
        parts = path.split("?")[0].strip("/").split("/")
        if method == "GET" and parts[0] == "capacities":
            capacity_id = parts[1]
            if capacity_id not in self.capacities:
                raise ApiError(method, 404)
            return {"id": capacity_id, "state": self.capacities[capacity_id]}
        if parts[:2] == ["admin", "domains"]:
            store, index = self.domains, 2
        elif parts[0] == "groups":
            store, index = self.groups, 1
        else:
            store, index = self.workspaces, 1
        if method == "GET":
            object_id = parts[index]
            if object_id not in store:
                raise ApiError(method, 404)
            return copy.deepcopy(store[object_id])
        if method == "POST":
            self.posts += 1
            if self.fail_at == self.posts:
                raise ApiError(method, 503)
            if parts[-1] == "roleAssignments":
                obj = {"id": str(uuid4()), **body}
                self.assignments.setdefault(parts[1], []).append(obj)
                return copy.deepcopy(obj)
            if parts[-1] == "assignToCapacity":
                self.workspaces[parts[1]]["capacityId"] = body["capacityId"]
                return {}
            if parts[-1] == "assignWorkspaces":
                for workspace in body["workspacesIds"]:
                    self.workspaces[workspace]["domainId"] = parts[2]
                return {}
            obj = {"id": str(uuid4()), **body}
            store[obj["id"]] = obj
            return copy.deepcopy(obj)
        if method == "PATCH":
            assignment = next(obj for obj in self.assignments[parts[1]] if obj["id"] == parts[-1])
            assignment.update(body)
            return copy.deepcopy(assignment)
        raise AssertionError((method, path))


class ReconcileTests(Fixture):
    def setUp(self):
        super().setUp()
        self.config = Config.parse(raw_config())
        self.client = FakeClient()

    def run_reconciler(self, apply=True, adopt=False, config=None):
        config = config or self.config
        state = State(self.path, config)
        reconciler = Reconciler(config, state, self.client, adopt, emit=lambda text: None)
        report = reconciler.plan()
        if apply:
            reconciler.execute()
        return report

    def test_plan_is_read_only_and_first_apply_then_repeat_is_idempotent(self):
        report = self.run_reconciler(False)
        self.assertTrue(all(action["action"] == "create" for action in report))
        self.assertFalse(self.path.exists())
        self.assertTrue(all(call[0] == "GET" for call in self.client.calls))
        self.run_reconciler()
        self.assertEqual(
            (len(self.client.domains), len(self.client.workspaces), len(self.client.groups)),
            (5, 16, 64),
        )
        self.assertEqual(sum(map(len, self.client.assignments.values())), 64)
        posts = self.client.posts
        report = self.run_reconciler()
        self.assertEqual(self.client.posts, posts)
        self.assertTrue(all(action["action"] == "reuse" for action in report))
        self.assertTrue(
            all(obj["capacityId"] == CAPACITY for obj in self.client.workspaces.values())
        )
        created = next(
            call[3] for call in self.client.calls if call[:3] == ("POST", "graph", "/groups")
        )
        self.assertEqual(
            created["owners@odata.bind"],
            [f"https://graph.microsoft.com/v1.0/directoryObjects/{OWNER}"],
        )
        self.assertLessEqual(len(created["mailNickname"]), 64)
        self.assertNotIn("members@odata.bind", created)

    def test_mixed_group_reuse_does_not_mutate_groups(self):
        raw = raw_config()
        raw["workspace_group_ids"] = {
            "sales-global-dev": {
                role: str(uuid4()) for role in ("admin", "member", "contributor", "viewer")
            }
        }
        for role, object_id in raw["workspace_group_ids"]["sales-global-dev"].items():
            self.client.groups[object_id] = {
                "id": object_id,
                "displayName": f"preexisting {role}",
                "securityEnabled": True,
            }
        self.run_reconciler(config=Config.parse(raw))
        self.assertEqual(
            len([call for call in self.client.calls if call[:2] == ("POST", "graph")]), 60
        )
        self.run_reconciler(config=Config.parse(raw))
        record = read_json(self.path)["groups"]["sales-global-dev/admin"]
        self.assertEqual(record["mode"], "reused")
        self.client.groups[record["id"]]["securityEnabled"] = False
        with self.assertRaisesRegex(BootstrapError, "securityEnabled"):
            self.run_reconciler(config=Config.parse(raw))

    def test_capacity_overrides_apply_to_creates_and_move_only_affected_workspaces(self):
        raw = raw_config() | {
            "domain_capacity_ids": {"it": DOMAIN_CAPACITY, "sales": DOMAIN_CAPACITY},
            "workspace_capacity_ids": {"sales-global-prod": WORKSPACE_CAPACITY.upper()},
        }
        config = Config.parse(raw)
        expected = {
            "it-governance-dev": DOMAIN_CAPACITY,
            "sales-global-dev": DOMAIN_CAPACITY,
            "sales-global-prod": WORKSPACE_CAPACITY,
            "finance-global-dev": CAPACITY,
        }
        topology = config.topology()["workspaces"]
        report = self.run_reconciler(config=config)
        created = {
            item["key"]: item["capacity_id"] for item in report if item["kind"] == "workspaces"
        }
        self.assertCountEqual(
            [call[2] for call in self.client.calls if call[2].startswith("/capacities/")],
            [f"/capacities/{capacity_id}" for capacity_id in set(expected.values())],
        )
        inventory = read_json(self.path)
        for key, capacity_id in expected.items():
            workspace_id = inventory["workspaces"][key]["id"]
            self.assertEqual(self.client.workspaces[workspace_id]["capacityId"], capacity_id)
            self.assertEqual(created[key], capacity_id)
            self.assertEqual(topology[key]["capacity_id"], capacity_id)

        key = "sales-global-prod"
        workspace_id = inventory["workspaces"][key]["id"]
        original_workspace = self.client.workspaces[workspace_id].copy()
        original_assignments = copy.deepcopy(self.client.assignments[workspace_id])
        posts = self.client.posts
        raw["workspace_capacity_ids"] = {}
        config = Config.parse(raw)
        report = self.run_reconciler(False, config=config)
        self.assertEqual(self.client.posts, posts)
        self.assertEqual(
            [item for item in report if item["action"] != "reuse"],
            [
                {
                    "action": "update",
                    "kind": "capacity",
                    "key": key,
                    "id": workspace_id,
                    "from_capacity_id": WORKSPACE_CAPACITY,
                    "capacity_id": DOMAIN_CAPACITY,
                }
            ],
        )
        self.run_reconciler(config=config)
        self.assertEqual(self.client.posts, posts + 1)
        self.assertEqual(
            self.client.workspaces[workspace_id],
            original_workspace | {"capacityId": DOMAIN_CAPACITY},
        )
        self.assertEqual(self.client.assignments[workspace_id], original_assignments)
        self.assertEqual(read_json(self.path), inventory)
        self.assertTrue(
            all(item["action"] == "reuse" for item in self.run_reconciler(config=config))
        )
        self.assertEqual(self.client.posts, posts + 1)

    def test_inactive_or_inaccessible_target_blocks_writes(self):
        config = Config.parse(raw_config() | {"domain_capacity_ids": {"sales": DOMAIN_CAPACITY}})
        self.client.capacities[DOMAIN_CAPACITY] = "Inactive"
        with self.assertRaisesRegex(BootstrapError, "must be Active"):
            self.run_reconciler(config=config)
        del self.client.capacities[DOMAIN_CAPACITY]
        with self.assertRaisesRegex(BootstrapError, r"Target Fabric capacity .*\(HTTP 404"):
            self.run_reconciler(config=config)
        self.assertEqual(self.client.posts, 0)
        self.assertFalse(self.path.exists())

    def test_conflict_requires_explicit_unique_adoption(self):
        object_id = str(uuid4())
        self.client.domains[object_id] = {"id": object_id, "displayName": "contoso-IT"}
        with self.assertRaisesRegex(BootstrapError, "adopt-existing"):
            self.run_reconciler()
        self.assertFalse(self.path.exists())
        self.run_reconciler(adopt=True)
        self.assertEqual(read_json(self.path)["domains"]["it"]["id"], object_id)
        self.path.unlink()
        another = str(uuid4())
        self.client.domains[another] = {"id": another, "displayName": "contoso-IT"}
        with self.assertRaisesRegex(BootstrapError, "ambiguous"):
            self.run_reconciler(adopt=True)

    def test_partial_failure_is_checkpointed_and_rerun_does_not_duplicate(self):
        self.client.fail_at = 9
        with self.assertRaises(ApiError):
            self.run_reconciler()
        state = read_json(self.path)
        self.assertEqual(len(state["domains"]), 5)
        self.assertEqual(len(state["workspaces"]), 1)
        self.assertEqual(len(state["groups"]), 1)
        self.client.fail_at = None
        self.run_reconciler()
        self.assertEqual(len(self.client.groups), 64)
        self.assertEqual(sum(map(len, self.client.assignments.values())), 64)

    def test_wrong_role_is_patched_and_unrelated_acl_preserved(self):
        self.run_reconciler()
        workspace = next(iter(self.client.workspaces))
        assignment = self.client.assignments[workspace][0]
        assignment["role"] = "Viewer"
        outsider = {
            "id": str(uuid4()),
            "principal": {"id": str(uuid4()), "type": "User"},
            "role": "Admin",
        }
        self.client.assignments[workspace].append(outsider)
        posts = self.client.posts
        self.run_reconciler()
        self.assertEqual(assignment["role"], "Admin")
        self.assertIn(outsider, self.client.assignments[workspace])
        self.assertEqual(self.client.posts, posts)
        self.assertTrue(any(call[0] == "PATCH" for call in self.client.calls))

    def test_capacity_update_waits_for_async_completion_and_fails_clearly_if_pending(self):
        reconciler = Reconciler(self.config, State(self.path, self.config), self.client)
        workspace_id = str(uuid4())
        self.client.request = Mock(
            side_effect=[
                {"capacityId": None},
                {"capacityId": str(uuid4())},
                {"capacityId": CAPACITY},
            ]
        )
        with patch("fabric_bootstrap.reconcile.time.sleep") as sleep:
            reconciler.wait_workspace(workspace_id, "capacityId", CAPACITY)
        self.assertEqual(self.client.request.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        self.client.request = Mock(return_value={"capacityId": None})
        with (
            patch("fabric_bootstrap.reconcile.time.sleep"),
            self.assertRaisesRegex(BootstrapError, "not yet confirmed"),
        ):
            reconciler.wait_workspace(workspace_id, "capacityId", CAPACITY)
        self.assertEqual(self.client.request.call_count, 30)

    def test_capacity_and_domain_drift_are_reconciled_without_resource_recreation(self):
        self.run_reconciler()
        workspace = next(iter(self.client.workspaces.values()))
        workspace["capacityId"], workspace["domainId"] = None, None
        report = self.run_reconciler()
        self.assertEqual(workspace["capacityId"], CAPACITY)
        self.assertEqual(workspace["domainId"], read_json(self.path)["domains"]["it"]["id"])
        self.assertEqual(len([item for item in report if item["action"] == "update"]), 2)
        self.assertEqual(len(self.client.workspaces), 16)

    def test_binding_stale_names_missing_ids_and_state_only_keys_fail_closed(self):
        self.run_reconciler()
        original = self.path.read_text(encoding="utf-8")
        for mutation in (
            lambda data: data.update(tenant_id=str(uuid4())),
            lambda data: data.update(organization_prefix="another"),
            lambda data: data["domains"].update(removed=data["domains"]["it"]),
            lambda data: data["workspaces"]["it-governance-dev"].update(id=str(uuid4())),
            lambda data: data["groups"]["it-governance-dev/admin"].update(display_name="bad"),
        ):
            data = json.loads(original)
            mutation(data)
            self.path.write_text(json.dumps(data), encoding="utf-8")
            posts = self.client.posts
            with self.assertRaises(BootstrapError):
                self.run_reconciler()
            self.assertEqual(self.client.posts, posts)
        self.path.write_text("invalid", encoding="utf-8")
        with self.assertRaises(BootstrapError):
            State(self.path, self.config)

    def test_exclusive_lock_and_atomic_checkpoints(self):
        state = State(self.path, self.config)
        with state.lock():
            with self.assertRaisesRegex(BootstrapError, "ONLY"):
                with state.lock():
                    self.fail("Lock must reject concurrent apply")
        self.assertFalse(self.path.with_suffix(".json.lock").exists())
        state.save()
        original = self.path.read_bytes()
        with patch("fabric_bootstrap.state.os.replace", side_effect=OSError("disk")):
            with self.assertRaisesRegex(BootstrapError, "checkpoint failed"):
                state.save()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.directory.glob("*.new")))

    def test_invalid_lock_metadata_blocks_apply_with_recovery_guidance(self):
        state = State(self.path, self.config)
        lock_path = self.path.with_name(self.path.name + ".lock")
        for content in ("null", "[]", "not-json"):
            with self.subTest(content=content):
                lock_path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(BootstrapError, "unreadable lock.*ONLY"):
                    with state.lock():
                        self.fail("An invalid existing lock must never be ignored")
                self.assertEqual(lock_path.read_text(encoding="utf-8"), content)

    def test_cli_plan_and_apply_use_the_same_resumable_inventory(self):
        config_path = self.directory / "config.json"
        config_path.write_text(json.dumps(raw_config()), encoding="utf-8")
        common = ["--config", str(config_path), "--state-file", str(self.path)]
        with (
            patch("fabric_bootstrap.http.credential_for"),
            patch("fabric_bootstrap.http.RestClient", return_value=self.client),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(main(["plan", *common]), 0)
            self.assertFalse(self.path.exists())
            self.assertTrue(all(call[0] == "GET" for call in self.client.calls))
            output.seek(0)
            output.truncate()
            self.assertEqual(main(["apply", *common]), 0)
            posts = self.client.posts
            output.seek(0)
            output.truncate()
            self.assertEqual(main(["apply", *common]), 0)
            self.assertEqual(self.client.posts, posts)
        self.assertEqual(len(read_json(self.path)["workspaces"]), 16)
        self.assertFalse(self.path.with_name(self.path.name + ".lock").exists())


def response(status=200, data=None, headers=None):
    result = Mock(status_code=status, headers=headers or {}, content=b"json")
    result.json.return_value = data if data is not None else {}
    return result


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.credential = Mock()
        self.credential.get_token.return_value = SimpleNamespace(token="SECRET")
        self.sleep = Mock()
        self.client = RestClient(self.credential, self.session, self.sleep)

    def test_separate_auth_audiences_and_no_redirects(self):
        self.session.request.return_value = response()
        self.client.request("fabric", "GET", "/workspaces")
        self.client.request("graph", "GET", "/groups")
        self.assertEqual(
            [call.args[0] for call in self.credential.get_token.call_args_list],
            ["https://api.fabric.microsoft.com/.default", "https://graph.microsoft.com/.default"],
        )
        self.assertFalse(self.session.request.call_args.kwargs["allow_redirects"])
        self.assertEqual(self.session.request.call_args.kwargs["timeout"], (10, 60))

    def test_429_honors_retry_after_get_retries_503_post_does_not(self):
        self.session.request.side_effect = [
            response(429, headers={"Retry-After": "3"}),
            response(503),
            response(),
        ]
        self.client.request("fabric", "GET", "/workspaces")
        self.sleep.assert_any_call(3)
        self.assertEqual(self.session.request.call_count, 3)
        self.session.reset_mock()
        self.session.request.side_effect = [response(503)]
        with self.assertRaisesRegex(ApiError, "not replayed"):
            self.client.request("fabric", "POST", "/workspaces", {})
        self.assertEqual(self.session.request.call_count, 1)

    def test_transport_timeout_post_is_never_replayed(self):
        import requests

        self.session.request.side_effect = requests.Timeout("potential secret content")
        with self.assertRaises(ApiError) as caught:
            self.client.request("graph", "POST", "/groups", {})
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(self.session.request.call_count, 1)

    def test_empty_202_capacity_acceptance_is_not_parsed_as_json(self):
        accepted = response(202)
        accepted.content = b""
        self.session.request.return_value = accepted
        self.assertEqual(
            self.client.request(
                "fabric", "POST", "/workspaces/id/assignToCapacity", {"capacityId": CAPACITY}
            ),
            {},
        )
        accepted.json.assert_not_called()

    def test_pagination_merges_and_rejects_off_host_before_token(self):
        self.session.request.side_effect = [
            response(
                data={
                    "value": [{"id": "one"}],
                    "@odata.nextLink": "https://graph.microsoft.com/v1.0/groups?$skiptoken=x",
                }
            ),
            response(data={"value": [{"id": "two"}]}),
        ]
        self.assertEqual(self.client.items("graph", "/groups"), [{"id": "one"}, {"id": "two"}])
        for malicious in (
            "http://graph.microsoft.com/v1.0/groups",
            "https://evil.example/v1.0/groups",
            "https://graph.microsoft.com@evil.example/v1.0/groups",
            "https://graph.microsoft.com:443/v1.0/groups",
        ):
            self.session.request.side_effect = [
                response(data={"value": [], "@odata.nextLink": malicious})
            ]
            self.credential.reset_mock()
            with self.assertRaises(BootstrapError):
                self.client.items("graph", "/groups")
            self.assertEqual(self.credential.get_token.call_count, 1)

    def test_auth_failure_does_not_leak_details(self):
        self.credential.get_token.side_effect = ClientAuthenticationError("SECRET")
        with self.assertRaises(BootstrapError) as caught:
            self.client.request("graph", "GET", "/groups")
        self.assertNotIn("SECRET", str(caught.exception))

    def test_programming_errors_are_not_hidden_as_authentication_errors(self):
        self.credential.get_token.side_effect = TypeError("invalid credential implementation")
        with self.assertRaisesRegex(TypeError, "invalid credential"):
            self.client.request("graph", "GET", "/groups")

    def test_workload_identity_is_explicitly_bound(self):
        credential = Mock()
        identity = SimpleNamespace(AzureCliCredential=Mock(), WorkloadIdentityCredential=credential)
        with patch.dict(sys.modules, {"azure.identity": identity}):
            with patch.dict("os.environ", {"AZURE_TENANT_ID": "other"}, clear=True):
                with self.assertRaisesRegex(BootstrapError, "match"):
                    credential_for("workload-identity", TENANT)
            with patch.dict(
                "os.environ",
                {
                    "AZURE_TENANT_ID": TENANT,
                    "AZURE_CLIENT_ID": OWNER,
                    "AZURE_FEDERATED_TOKEN_FILE": "federated-token",
                },
                clear=True,
            ):
                credential_for("workload-identity", TENANT)
                credential.assert_called_once_with(
                    tenant_id=TENANT, client_id=OWNER, token_file_path="federated-token"
                )
            credential_for("azure-cli", TENANT)
            identity.AzureCliCredential.assert_called_once_with(tenant_id=TENANT)

    def test_cli_auth_error_is_clear(self):
        with redirect_stderr(io.StringIO()) as stderr:
            result = main(["apply", "--config", "nonexistent.json"])
        self.assertEqual(result, 1)
        self.assertIn("valid JSON", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
