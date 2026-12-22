# Deployment preconfiguration

Choose **one** option per deployment. Both need an approved target Microsoft Entra tenant and approval for topology, capacity use, and group access. Reuse an existing active capacity by its **Fabric GUID** (not an Azure ARM resource ID), or opt in to capacity provisioning with the [Terraform workflow](../terraform/README.md#provision-capacities-in-the-same-workflow) or [Python workflow](../python/README.md#provision-capacities-in-the-same-workflow). Keep each target's configuration and state/inventory distinct and never point both tools at the same managed resources.

## Local file conventions

Run commands from the selected option directory. `.gitignore` covers the default paths below and any `.local/` directory, which is the recommended place for custom names and sensitive exports. Create it from the option directory with `New-Item -ItemType Directory -Force .local`. Supply custom paths explicitly; neither tool searches `.local/` for inputs or state on its own.

| Purpose | Existing example | Ignored path, relative to option directory |
|---|---|---|
| Terraform desired inputs | [terraform.tfvars.example](../terraform/terraform.tfvars.example) | `terraform.tfvars` (automatic), or `.local/sandbox.tfvars` with `-var-file=.local/sandbox.tfvars` |
| Terraform Azure state backend | [backend.tf.example](../terraform/backend.tf.example) and [backend.hcl.example](../terraform/backend.hcl.example) | `backend.tf` at the Terraform root, `backend.hcl` (or `.local/sandbox.hcl` with `-backend-config=.local/sandbox.hcl`) |
| Terraform state, plan and exports | None | `terraform.tfstate` (including backups and `terraform.tfstate.d/` for local workspaces); `bootstrap.tfplan` for a saved plan; `.local/` for arbitrarily named plans, state backups, plan JSON and inventory exports |
| Python desired inputs | [config.example.json](../python/config.example.json) | `config.json`, `config.sandbox.local.json` or `.local/sandbox.json`, selected with `--config` |
| Python inventory and output | None | `deployment-state.json` or `.local/sandbox-inventory.json`, selected with `--state-file`; `.local/` also covers custom lock, staging and output files |

Use only one Terraform input source for a deployment. If choosing a custom `-var-file`, remove or move aside unintended `terraform.tfvars` or `*.auto.tfvars` files. An active backend block belongs at `terraform/backend.tf`, not in `.local/`. Do not work around state checks by switching paths or enabling a second backend for existing resources.

Ignore rules are not security controls and do not untrack files. Verify a new private path with `git check-ignore -v -- <path>` in the actual worktree and inspect staged files before committing. Keep private files out of shared folders and artifacts, limit access and retention, and back up authoritative state securely.

### Authentication inputs

There is **no `.env` loader**. `.env` and `.env.*` are ignored as a precaution, not as supported setup files. Set the documented PowerShell `$env:` variables in the same shell that runs the commands, or inject them into the deployment job's environment. Keep tokens out of tfvars, backend HCL, JSON, shell logs and plans. Any federated token file must be created and protected by the approved runner (prefer a path outside the checkout); the examples do not generate tokens.

Both deployment options accept optional [domain and workspace capacity overrides](../README.md#configuration). Use existing capacity GUIDs; keep `capacity_id` as the fallback.

## Terraform setup

1. Install Terraform **>= 1.9.0, < 2.0.0** and Azure CLI for interactive use. Use the included provider lock file; Fabric `~> 1.16.0` runs with preview enabled, and AzureAD is `~> 3.10.0`. `terraform-docs` 0.20.x is only needed to regenerate or check generated docs.
2. Copy the tfvars example and replace the prefix, capacity GUID, and business domain/project settings as needed. Set `production_enabled` per project and choose all four existing group GUIDs per workspace or create four groups. Review the optional new-group owners; omission uses the authenticated deployer's object ID.
3. Use the [Terraform quick start](../terraform/README.md#quick-start-powershell) for Azure CLI sign-in and plan/apply. Before production `init`, copy the backend examples and select the already provisioned storage subscription, resource group, storage account, private container and state key. For an existing stack, preserve the original state/key or perform a reviewed migration.
4. Review the [permissions and GitHub OIDC example](../terraform/docs/operations.md#identity-and-permissions). Azure Storage access is separate from Fabric and Graph. Before applying, inspect `terraform show` and approve the saved plan; restrict access to the plan, state, and outputs.

## Python setup

1. Install Python **>= 3.11** with `venv` and `pip`. Use the [installation commands](../python/README.md#install) to install the package and its version-constrained `requests` and `azure-identity` dependencies. Install Azure CLI only if using its authentication mode.
2. Copy the JSON example; replace its tenant and capacity GUIDs, and choose a prefix and domain/project topology. Replace the placeholder owner object ID with approved Entra owner IDs if creating any groups. Supply all four group object IDs for each workspace that reuses groups. The [JSON reference](../python/README.md#configuration) describes all keys.
3. Run offline `validate`, then use the [Azure CLI or workload-identity authentication instructions](../python/README.md#authentication-and-permissions) for online plan and apply. Use the same config, auth mode, and authoritative inventory on both runs.
4. Review the [plan/apply and inventory procedures](../python/README.md#validate-plan-apply). Apply rechecks live resources; it does not consume the earlier plan. Persist the inventory in protected storage between runs and serialize deployments; the tool locks one local file, not multiple runners.
