import argparse
import json
import sys
from pathlib import Path

from .config import BootstrapError, Config, read_json
from .state import State


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Microsoft Fabric Domain Bootstrap (checkpointed deployment, no deletes)"
    )
    parser.add_argument("command", choices=("validate", "plan", "apply"))
    parser.add_argument("--config", required=True)
    parser.add_argument("--state-file", default="deployment-state.json")
    parser.add_argument("--adopt-existing", action="store_true")
    parser.add_argument(
        "--approve-capacity-create",
        action="store_true",
        help="Allow the apply command to create explicitly configured billable capacities",
    )
    parser.add_argument("--auth", choices=("azure-cli", "workload-identity"), default="azure-cli")
    args = parser.parse_args(argv)
    try:
        config = Config.parse(read_json(args.config))
        if args.command == "validate":
            print(json.dumps(config.topology(), indent=2))
            return 0
        if Path(args.config).resolve() == Path(args.state_file).resolve():
            raise BootstrapError("Config and state paths must differ")
        from .http import RestClient, credential_for
        from .reconcile import Reconciler

        client = RestClient(credential_for(args.auth, config.tenant_id))

        def preflight(state):
            setup = config.capacity_setup
            if setup is None:
                reconciler = Reconciler(config, state, client, args.adopt_existing)
                return reconciler, reconciler.plan(), None, []
            from .capacity import CapacityProvisioner

            provisioner = CapacityProvisioner(setup, client, config.tenant_id)
            capacity_actions, ids = provisioner.plan()
            reconciler = Reconciler(setup.resolve(config, ids), state, client, args.adopt_existing)
            return reconciler, reconciler.plan(), provisioner, capacity_actions

        state = State(args.state_file, config)
        if args.command == "plan":
            _, actions, _, capacity_actions = preflight(state)
            print(
                json.dumps(
                    {
                        "actions": actions,
                        "inventory_path": str(state.path),
                        **({"capacity_actions": capacity_actions} if config.capacity_setup else {}),
                    },
                    indent=2,
                )
            )
        else:
            with state.lock():
                state = State(args.state_file, config)
                reconciler, _, provisioner, capacity_actions = preflight(state)
                if (
                    any(item["action"] == "create" for item in capacity_actions)
                    and not args.approve_capacity_create
                ):
                    raise BootstrapError(
                        "Review the capacity plan, then pass --approve-capacity-create"
                    )
                # Persist an empty bound inventory and verify writability before any remote create.
                state.save()
                if provisioner is not None and capacity_actions:
                    ids = provisioner.apply(capacity_actions)
                    resolved = provisioner.setup.resolve(config, ids)
                    reconciler = Reconciler(resolved, state, client, args.adopt_existing)
                    reconciler.plan()
                actions = reconciler.execute()
                print(
                    json.dumps(
                        {
                            "result": "applied",
                            "actions": actions,
                            "inventory_path": str(state.path),
                        },
                        indent=2,
                    )
                )
        return 0
    except (BootstrapError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
