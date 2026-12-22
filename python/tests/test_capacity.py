import copy
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_bootstrap import CAPACITY, DOMAIN_CAPACITY, OWNER, TENANT, FakeClient

from fabric_bootstrap.capacity import OWNER_TAG, CapacityProvisioner
from fabric_bootstrap.cli import main
from fabric_bootstrap.config import BootstrapError, Config
from fabric_bootstrap.http import ApiError


def manifest():
    return {
        "tenant_id": TENANT,
        "group_owner_object_ids": [OWNER],
        "capacities": {
            "shared": {"existing_id": CAPACITY},
            "sales": {
                "create": {
                    "name": "contososalessandbox",
                    "region": "westeurope",
                    "sku": "F8",
                    "admins": ["admin@contoso.example"],
                }
            },
        },
        "capacity_provisioning": {
            "subscription_id": "66666666-6666-4666-8666-666666666666",
            "resource_group_name": "rg-sandbox",
            "deployment_id": "77777777-7777-4777-8777-777777777777",
        },
        "capacity_placement": {
            "default": "shared",
            "domains": {"sales": "sales"},
            "workspaces": {"sales-global-prod": "shared"},
        },
    }


class CapacityClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.arm = {}
        self.visible = True
        self.puts = 0

    def request(self, service, method, path, body=None, params=None):
        if service != "arm":
            return super().request(service, method, path, body, params)
        self.calls.append((method, service, path))
        arm_id = path.split("?")[0]
        if method == "PUT":
            self.puts += 1
            self.arm[arm_id] = body | {
                "properties": body["properties"] | {"provisioningState": "Succeeded"}
            }
            return {}
        if "/providers/" not in path:
            return {"tenantId": TENANT}
        if arm_id not in self.arm:
            raise ApiError(method, 404, "ResourceNotFound")
        return copy.deepcopy(self.arm[arm_id])

    def items(self, service, path, collection="value", params=None):
        if path == "/capacities":
            return (
                [
                    {"azureResourceId": resource, "state": "Active", "id": DOMAIN_CAPACITY}
                    for resource in self.arm
                ]
                if self.visible
                else [
                    {"displayName": "contososalessandbox", "id": DOMAIN_CAPACITY, "state": "Active"}
                ]
            )
        return super().items(service, path, collection, params)


class CapacityTests(unittest.TestCase):
    def test_alias_formats_reject_unsafe_or_unused_specifications(self):
        for invalid in (
            {"capacity_id": CAPACITY},
            {"capacity_placement": {"default": "shared"}},
            {"capacity_placement": {"default": "sales", "workspaces": {"unknown": "shared"}}},
            {"capacities": {"shared": {"existing_id": CAPACITY, "create": {}}}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(BootstrapError):
                Config.parse(manifest() | invalid)

    def test_pending_discovery_recovers_without_second_put_or_name_matching(self):
        config = Config.parse(manifest())
        setup = config.capacity_setup
        client = CapacityClient()
        client.visible = False
        provisioner = CapacityProvisioner(setup, client, TENANT, attempts=1)
        actions, ids = provisioner.plan()
        self.assertEqual(ids, {"shared": CAPACITY})
        self.assertEqual(actions[0]["action"], "create")
        with self.assertRaisesRegex(BootstrapError, "not active or visible"):
            provisioner.apply(actions)
        self.assertEqual(client.puts, 1)

        client.visible = True
        actions, ids = provisioner.plan()
        self.assertEqual(actions[0]["action"], "reuse")
        self.assertEqual(provisioner.apply(actions), ids)
        self.assertEqual(client.puts, 1)

        client.arm[actions[0]["arm_id"]]["tags"].pop(OWNER_TAG)
        with self.assertRaisesRegex(BootstrapError, "not owned"):
            provisioner.plan()
        self.assertEqual(client.puts, 1)

    def test_cli_mixed_plan_approval_apply_and_noop(self):
        self.run_cli_case(manifest(), expected_puts=1, dedicated=DOMAIN_CAPACITY)

    def test_cli_all_new_and_all_existing(self):
        new = manifest()
        del new["capacities"]["shared"]
        new["capacity_placement"] = {"default": "sales"}
        self.run_cli_case(new, expected_puts=1, dedicated=DOMAIN_CAPACITY)
        existing = manifest()
        del existing["capacity_provisioning"]
        existing["capacities"]["sales"] = {"existing_id": DOMAIN_CAPACITY}
        self.run_cli_case(existing, expected_puts=0, dedicated=DOMAIN_CAPACITY)

    def run_cli_case(self, raw, expected_puts, dedicated):
        client = CapacityClient()
        with TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            state = Path(directory) / "state.json"
            config.write_text(json.dumps(raw), encoding="utf-8")
            args = ["--config", str(config), "--state-file", str(state)]
            with (
                patch("fabric_bootstrap.http.credential_for"),
                patch("fabric_bootstrap.http.RestClient", return_value=client),
                redirect_stdout(io.StringIO()) as output,
                redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(main(["plan", *args]), 0, errors.getvalue())
                plan = json.loads(output.getvalue())
                self.assertEqual(len(plan["capacity_actions"]), expected_puts)
                self.assertFalse(state.exists())
                self.assertEqual((client.puts, client.posts), (0, 0))
                if expected_puts:
                    self.assertEqual(main(["apply", *args]), 1)
                    self.assertIn("--approve-capacity-create", errors.getvalue())
                    self.assertEqual((client.puts, client.posts), (0, 0))
                self.assertEqual(
                    main(["apply", "--approve-capacity-create", *args]), 0, errors.getvalue()
                )
                self.assertEqual(client.puts, expected_puts)
                self.assertEqual(len(client.workspaces), 16)
                workspaces = {
                    obj["displayName"]: obj["capacityId"] for obj in client.workspaces.values()
                }
                self.assertEqual(workspaces["contoso-sales-global-dev"], dedicated)
                self.assertEqual(
                    workspaces["contoso-sales-global-prod"],
                    dedicated if len(raw["capacities"]) == 1 else CAPACITY,
                )
                posts = client.posts
                self.assertEqual(main(["apply", *args]), 0, errors.getvalue())
                self.assertEqual((client.puts, client.posts), (expected_puts, posts))
                if not expected_puts:
                    self.assertFalse(any(call[1] == "arm" for call in client.calls))
