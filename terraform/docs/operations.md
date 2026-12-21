# Operations

## Deployment prerequisites

Use Terraform **>= 1.9.0, < 2.0.0**; runtime validation used **1.10.5**. Provider constraints are Fabric **`~> 1.15.1`** and AzureAD **`~> 3.10.0`**. Preserve the committed lock file with Windows/Linux checksums and review provider upgrades. Fabric domain/workspace assignments need provider `preview = true`; acceptance of preview behavior is a deployment prerequisite.

Use a supported, already provisioned Fabric capacity GUID, not an Azure resource ID. Capacity provisioning and state-storage provisioning are external responsibilities.

### Identity and permissions

Use least privilege for the chosen deployment mode. Authentication, API permission consent, Fabric roles, tenant switches, and Azure storage authorization are distinct controls; obtaining a token does not establish sufficient authorization.

Root provider configuration does not force an authentication mode. Interactive use defaults to Azure CLI authentication; sign in to the intended tenant with Azure CLI before running Terraform. OIDC can instead be selected through the environment as illustrated below. The repository's validation CI has **no cloud identity and no CD/deployment job**.

| Area | Requirement and verification |
| --- | --- |
| Domains | The caller must be a Fabric administrator for domain operations. Confirm that the actual user/service-principal context is supported by the pinned provider and the tenant API. |
| Workspaces and capacity | Enable workspace creation for the caller. Use capacity Contributor/Admin on the target capacity and Workspace Admin on managed workspaces to assign all four roles (including Admin) and change existing capacity assignments. Verify tenant restrictions with the capacity administrator. |
| Service principal access | A Fabric administrator must review settings for service principals using Fabric APIs, creating workspaces, accessing read-only admin APIs, and accessing admin APIs used for updates. Enable the switches needed by the actual operations, scoped to approved security groups where supported; one switch does not enable every API. |
| Managed Entra groups | For delegated use, the pinned provider documents Groups Administrator, User Administrator or Global Administrator; prefer Groups Administrator. For an app, the documented Graph creation path uses admin-consented `Group.Create` plus owner-type read permission (`User.Read.All` for user owners, `Application.Read.All` for other service principals; `Directory.Read.All` covers either). Confirm the app can also look up, refresh and manage its groups with the approved grants. Creation consent alone does not establish lifecycle access; do not default to blanket `Directory.ReadWrite.All`. |
| Existing group IDs | All four group object IDs must be valid and assignable. An existing-ID-only configuration makes no Graph group lookups or group-management calls and does not require Microsoft Graph permissions for those assignments. Fabric can still enforce principal eligibility and API restrictions. Mixed configurations still need Graph permissions for the workspaces whose groups are created. |
| Remote state | The backend identity needs data-plane access to the state container, normally narrowly scoped Storage Blob Data Contributor, plus any permissions required by the chosen backend discovery method. This is separate from Fabric/Graph access. |

Provider/API support for service principals and domain operations can impose additional restrictions. Verify the pinned provider documentation and perform a controlled tenant validation before approving unattended deployment. Do not resolve an unsupported identity flow by granting broad directory permissions.

References: [Fabric provider 1.15.1](https://registry.terraform.io/providers/microsoft/fabric/1.15.1/docs), [AzureAD group permissions in 3.10.0](https://registry.terraform.io/providers/hashicorp/azuread/3.10.0/docs/resources/group), and [Fabric service-principal OIDC guide](https://github.com/microsoft/terraform-provider-fabric/blob/v1.15.1/docs/guides/auth_spn_oidc.md).

### OIDC example: authentication, not automatic deployment

For a future approved GitHub Actions runner, create an Entra application/service principal and an exact federated trust for the intended repository and protected environment or branch. Use audience `api://AzureADTokenExchange`. A job needs `id-token: write` and normally `contents: read`; these permissions alone do not authorize Fabric deployment.

Example job configuration fragment:

```yaml
permissions:
  id-token: write
  contents: read
env:
  FABRIC_USE_OIDC: "true"
  FABRIC_TENANT_ID: ${{ vars.AZURE_TENANT_ID }}
  FABRIC_CLIENT_ID: ${{ vars.AZURE_CLIENT_ID }}
  ARM_USE_OIDC: "true"
  ARM_TENANT_ID: ${{ vars.AZURE_TENANT_ID }}
  ARM_CLIENT_ID: ${{ vars.AZURE_CLIENT_ID }}
  ARM_SUBSCRIPTION_ID: ${{ vars.AZURE_SUBSCRIPTION_ID }}
  ARM_USE_AZUREAD: "true"
```

Fabric uses the `FABRIC_*` settings; AzureAD and the optional Azure backend use the relevant `ARM_*` settings. `ARM_SUBSCRIPTION_ID` and `ARM_USE_AZUREAD` in this example are for the remote state backend; omit them for local-state evaluation. The providers/backend can obtain the GitHub runner's OIDC request context; these environment variables do not manufacture a token in a local shell. Check for conflicting credentials inherited from the runner. Keep tokens out of logs and files.

This is an illustrative fragment, **not an included CD pipeline**. Add protected approvals, restricted runner/repository access, and a reviewed-plan-to-apply boundary before implementing deployment automation. Do not run privileged deployment on untrusted pull-request code.

## State and deployment runbook

Run all Terraform commands from `terraform/`; from the repository root, enter it with `cd terraform`. The [Terraform README](../README.md) contains the quick start and [flat-layout state migration procedure](../README.md#state-migration-from-the-former-flat-layout). Existing deployments must retain their original state and backend key, not create a second stack.

### State storage

Local state is suitable only for controlled evaluation. For shared operations, opt in to an Azure `azurerm` backend using [backend.tf.example](../backend.tf.example) and [backend.hcl.example](../backend.hcl.example):

1. Have the platform owner provision the storage account and private state container outside this stack.
2. Configure access restrictions, encryption, blob versioning/soft delete, recovery procedures, and identity-based least-privilege access. Confirm the backend's locking works.
3. Copy the templates locally and fill in the external storage coordinates. Use a unique state key for a new organization/stack; preserve the exact existing key when relocating an already deployed stack.
4. Authenticate, then initialize the backend. On an existing deployment, back up state securely and explicitly migrate it rather than silently starting an empty state.

```powershell
Copy-Item .\backend.tf.example .\backend.tf
Copy-Item .\backend.hcl.example .\backend.hcl
# Edit backend.hcl with the external storage coordinates before initialization.
terraform init -backend-config=backend.hcl
# For an existing local state, use this migration command instead:
# terraform init -migrate-state -backend-config=backend.hcl
```

The backend does not create its own storage. For Azure CLI authentication, set `ARM_SUBSCRIPTION_ID` to the state-storage subscription in the same shell before initializing. Do not use `-reconfigure` as a substitute for a reviewed state migration.

### Plan, apply, and handover

1. Prepare private input values using the [Terraform README](../README.md) and [example configuration](../terraform.tfvars.example). Confirm the capacity GUID, organization prefix, business-domain map, and group strategy for each workspace. Initialize using the backend procedure above, or run `terraform init` for an explicitly approved local-state evaluation.
2. Run the repository's validation/tests and the following checks from `terraform/`:

   ```powershell
   terraform fmt -check -recursive
   terraform validate
   terraform plan -out=bootstrap.tfplan
   terraform show bootstrap.tfplan
   ```

3. Review creates, role assignments, capacity assignments, deletes/replacements, preview resources, and group reuse. With variable defaults or the copied `terraform.tfvars.example` and managed groups, expect five domains, **16 workspaces and 64 security groups**. Setting `production_enabled = true` adds one workspace and four groups per project. Resource totals also include assignments.
4. After approval, apply that exact saved plan:

   ```powershell
   terraform apply bootstrap.tfplan
   terraform output -json workspace_inventory
   ```

5. Record the inventory in an access-controlled operational system. Verify domains, actual workspace capacity assignments, and four group-role assignments per workspace. Ask group owners to populate approved memberships and test effective access.
6. Confirm the deployer is still creator Admin; treat this as residual privileged access requiring separate governance. This bootstrap does not remove that assignment.
7. Complete the monitoring checklist below. A successful apply alone is not monitoring acceptance.

State, backups, saved plans, and plan JSON can contain sensitive data even when CLI output is marked sensitive. Restrict access and retention; encrypt artifacts and avoid public CI artifacts. **Never commit real tfvars files, Terraform state, saved plans, secrets, or tokens.** Commit only sanitized examples. Do not pass backend secrets in committed HCL or command-line arguments.

### Changes, drift, and recovery

- Review drift with `terraform plan`; do not automatically apply unexpected privilege or capacity changes.
- Preserve stable domain/project keys. Renames/rekeys, organization-prefix changes, removed map entries, and disabling project production can be destructive. Review state moves/imports before attempting identity-preserving refactors.
- Child-resource destroy guards are not comprehensive protection if the module/configuration is removed. Require a separate approval for destructive changes and review the plan even when guards exist.
- If an apply fails partway, inspect state and the actual tenant, then replan. Use reviewed imports for resources created outside the expected state; do not blindly recreate or delete them.
- Use backend recovery/version history under an incident procedure. Prevent concurrent writers and confirm resource ownership before restoring state.
- Do not run `terraform destroy` against a live organization as a routine cleanup. This stack does not own the capacity, existing groups, group memberships, or separately installed monitoring solutions.

## Monitoring: explicit post-deployment work

**No monitoring is automatically activated.** The IT governance and ingestion workspaces are ordinary Fabric workspaces. This bootstrap does not create monitoring items, connect telemetry, install the Capacity Metrics app, or provision the admin monitoring workspace. Empty Eventhouses or synthetic records are not evidence of live monitoring.

### Distinct monitoring surfaces

| Surface | Setup and limitations |
| --- | --- |
| Workspace monitoring | Configure individually for each source workspace. Central monitoring destinations must be in the same region as their sources. There can be only one collecting monitoring item per source; the destination cannot subsequently be changed. Default retention is 30 days. Logs can contain sensitive information and consume capacity. Validate supported workloads/events rather than treating this as a tenant-wide audit. |
| Fabric Capacity Metrics app | A capacity administrator installs/configures the app; Microsoft recommends a Power BI Pro license. Installation **creates its own workspace**. Do not claim it is installed into a Terraform-created IT governance workspace. Use it to assess shared-capacity consumption and contention, with access appropriate to operational visibility. |
| Admin monitoring workspace | A separate Microsoft-managed workspace, not provisioned by this bootstrap. First access by a Fabric administrator triggers setup; that administrator's Fabric admin role must be assigned **directly**, not through a group. Its Govern report provides tenant visibility; it is not the same thing as source-workspace monitoring or the Capacity Metrics app workspace. |
| Copilot consumption | Copilot CU usage in Capacity Metrics is consumption evidence, **not a complete AI audit trail**. Establish separate governance and auditing controls for the AI features actually used. |
| Fabric Data Agent audit | Microsoft Purview auditing for Data Agent is a separate preview capability requiring tenant review/approval and the documented prerequisites. It is not enabled by these Terraform resources or implied by Copilot metrics. |

For central workspace monitoring, choose the source/destination design **before** activation. Do not assume one IT destination is valid for every source: confirm actual regions, permissions, destination eligibility, retention, data classification, and capacity budget. Plan any future migration around the documented destination restriction rather than promising an in-place switch.

### Acceptance checklist

Keep evidence in an approved restricted system; do not commit real log samples or tenant exports.

| Action | Accountable owner | Acceptance evidence |
| --- | --- | --- |
| Verify topology, stable IDs, domains, and capacity assignment | Fabric platform owner | Timestamped inventory reconciliation: five domains and 16 workspaces with variable defaults or the copied example; actual capacity GUID checked |
| Verify four role groups per workspace, chosen create/reuse strategy, and creator Admin | Identity owner with workspace owner | Reviewed group object IDs, role assignments, membership approvals, and documented residual creator access |
| Design central monitoring routing and obtain data/cost approval | Monitoring owner with privacy and capacity owners | Per-source destination/region matrix, classification decision, retention decision, and capacity budget |
| Enable monitoring individually for approved source workspaces | Source workspace administrator | Source ID, collecting item ID, destination ID, activation date, and confirmation of one collecting item per source |
| Confirm real collection and restrict log access | Monitoring owner | A real supported workload event observed in the destination with source/time correlation and an access test; unsupported or unconfigured sources explicitly listed |
| Install/configure Capacity Metrics app separately | Capacity administrator | App's independently created workspace ID, successful capacity selection, refresh evidence, and reviewed reader access |
| Access and review Microsoft-managed admin monitoring | Fabric administrator | Microsoft-managed workspace ID, direct Fabric admin role assignment checked, successful refresh, and Govern report review recorded |
| Define AI consumption and audit coverage separately | AI governance and compliance owners | Copilot CU review plus an explicit coverage/gaps register; Data Agent/Purview preview approval and audit evidence only if separately enabled |
| Establish ongoing checks and incident handling | Operations lead | Named on-call owner, review cadence, retention/access reviews, capacity thresholds, and tested escalation procedure |

If a capability is unavailable, unsupported, or awaiting approval, mark it **not enabled**, name the owner, and record the follow-up. Do not mark the checklist complete based solely on workspace creation, a successful Terraform plan/apply, or placeholder telemetry. Operational dashboards do not by themselves establish alerting, regulatory compliance, complete AI auditing, or dev/prod compute isolation.

### Microsoft references

- [Enable workspace monitoring](https://learn.microsoft.com/en-us/fabric/fundamentals/enable-workspace-monitoring)
- [Workspace monitoring overview](https://learn.microsoft.com/en-us/fabric/fundamentals/workspace-monitoring-overview)
- [Install the Fabric Capacity Metrics app](https://learn.microsoft.com/en-us/fabric/enterprise/metrics-app-install)
- [Admin monitoring workspace](https://learn.microsoft.com/en-us/fabric/admin/monitoring-workspace)
- [Copilot in Fabric consumption](https://learn.microsoft.com/en-us/fabric/fundamentals/copilot-fabric-consumption)
- [Data Agent governance with Microsoft Purview](https://learn.microsoft.com/en-us/fabric/data-science/data-agent-purview-governance)
