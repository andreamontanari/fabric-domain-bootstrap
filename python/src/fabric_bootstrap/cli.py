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

        # Acquire the lock before loading state so a waiting run cannot use an old snapshot.
        state = State(args.state_file, config)
        if args.command == "plan":
            reconciler = Reconciler(
                config,
                state,
                RestClient(credential_for(args.auth, config.tenant_id)),
                args.adopt_existing,
            )
            print(
                json.dumps(
                    {"actions": reconciler.plan(), "inventory_path": str(state.path)}, indent=2
                )
            )
        else:
            with state.lock():
                state = State(args.state_file, config)
                # Persist an empty bound inventory and verify writability before any remote create.
                state.save()
                reconciler = Reconciler(
                    config,
                    state,
                    RestClient(credential_for(args.auth, config.tenant_id)),
                    args.adopt_existing,
                )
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
