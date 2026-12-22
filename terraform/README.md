# Microsoft Fabric Domain Bootstrap with Terraform

Terraform template for a scalable **organizational foundation**, not a complete enterprise landing zone. Creates five Fabric domains, **16 workspaces and 64 Entra security groups by default**, on one existing capacity unless placement is overridden. Tenant policy, monitoring enrollment, data workloads, group membership and production certification remain explicit customer responsibilities.

## Architecture and naming

```text
Existing shared Fabric capacity (capacity_id)
|-- IT domain
|   |-- contoso-it-governance-dev / -prod
|   `-- contoso-it-ingestion-dev / -prod
|-- Sales domain
|   |-- contoso-sales-global-dev / -prod
|   `-- contoso-sales-project01-dev [optional -prod]
|-- Finance domain
|   |-- contoso-finance-global-dev / -prod
|   `-- contoso-finance-project01-dev [optional -prod]
|-- Marketing domain
|   |-- contoso-marketing-global-dev / -prod
|   `-- contoso-marketing-project01-dev [optional -prod]
`-- R&D domain (slug: rnd)
    |-- contoso-rnd-global-dev / -prod
    `-- contoso-rnd-project01-dev [optional -prod]
```

Workspaces: `<organization>-<domain-slug>-<workload>-<dev|prod>`.
Domains: `<organization>-<display-name>`, e.g. `contoso-R&D`.
Groups: `sg-<workspace-name>-<admin|member|contributor|viewer>`.
Every rendered domain name, including IT, is limited to 40 characters: the organization prefix, one hyphen, and the trimmed display name all count.
Each workspace gets exactly four group role assignments, including IT. Domain grouping **does not grant access or provide security isolation**. Dev and prod share compute and can contend when assigned to the same capacity.

See [architecture and naming](docs/architecture.md) and [monitoring, permissions and operations](docs/operations.md). The IT workspaces provide destinations for your governance/ingestion solutions; they **do not automatically enable monitoring**. Capacity Metrics and Admin monitoring use separate Microsoft-created workspaces, outside this template.

## Terraform directory

```text
terraform/
|-- main.tf / variables.tf / outputs.tf / providers.tf / versions.tf
|-- capacity.tf / Resolve-FabricCapacity.ps1   # Optional capacity provisioning
|-- modules/workspace/          # Workspace + four groups/role assignments
|-- tests/                     # Mocked provider tests, no tenant required
|-- docs/                      # Architecture and operator checklists
|-- .terraform-docs.yml         # Recursive README generation
|-- terraform.tfvars.example
`-- backend*.example           # Opt-in existing Azure Storage backend
```

The Terraform job in the repository-level `.github/workflows/` validates this directory; it never automatically applies it. A separate job validates the Python alternative.

## Prerequisites

- Terraform >= 1.9.0, < 2.0.0 (tested with 1.10.5); Azure CLI for interactive authentication. `terraform-docs` 0.20.x is for generating/checking the reference, not deploying.
- For existing-only deployments, bring a paid, active Fabric capacity and its **Fabric GUID**, not an Azure ARM resource ID. To create capacities instead, see [Provision capacities in the same workflow](#provision-capacities-in-the-same-workflow).
- An approved deployment identity with Fabric administrator authority for domains, capacity assignment/workspace creation authority, and applicable Fabric API/admin API tenant settings enabled. Graph consent is separate: creating groups requires suitable group-create/owner permissions; reuse-only mode does not look up groups through Graph. See the [permission checklist](docs/operations.md).
- Provider preview is explicitly enabled because domain workspace assignment remains in preview in Fabric provider 1.16.0. Review customer preview policies before adoption. Provider patch versions are constrained and a multi-platform dependency lock file is committed.

## Quick start (PowerShell)

Prepare private inputs using the [preconfiguration guide](../docs/PRECONFIGURATION.md). Authenticate using Azure CLI for an interactive evaluation; for unattended use, follow the [OIDC setup](docs/operations.md#oidc-example-authentication-not-automatic-deployment) instead. Use a fresh shell/job without conflicting credentials.

```powershell
cd terraform # From the repository root; run all commands below in this directory.
az login --tenant "<tenant-id>" --allow-no-subscriptions
$env:FABRIC_TENANT_ID = "<tenant-id>"
$env:ARM_TENANT_ID = "<tenant-id>"
Copy-Item terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars: capacity_id, organization_prefix and project names.
```

The example preserves the default **16 workspaces / 64 groups** topology. Set a project's `production_enabled` to `true` to add its production workspace and four groups. Supplying `domains` replaces the whole default map; it is not a partial merge. IT always has both governance and ingestion, dev and prod.

**Before production**, configure remote state. The storage account/container must already exist, with private access, encryption, recovery/versioning, and approved access controls. The identity needs Storage Blob Data Contributor (or an equivalent narrowly scoped role). The Azure backend and Fabric authenticate independently:

```powershell
Copy-Item backend.tf.example backend.tf
Copy-Item backend.hcl.example backend.hcl
# Edit backend.hcl with the existing storage resource names.
$env:ARM_SUBSCRIPTION_ID = "<state-storage-subscription-id>"
terraform init -backend-config=backend.hcl
```

For a disposable local-state evaluation only, omit those copies and run `terraform init`. Local state is sensitive and has no shared locking or centralized recovery. If moving existing local state, use a reviewed `terraform init -migrate-state` operation and verify the resulting backend.

```powershell
terraform fmt -check -recursive
terraform validate
terraform test
terraform plan -out=bootstrap.tfplan
terraform show bootstrap.tfplan
# Review the complete plan, preview usage, permissions and costs before applying.
terraform apply bootstrap.tfplan
terraform output -json workspace_inventory
```

Do not upload plan/state files or real variable files. No live deployment is performed by this repository's CI.

## Capacity placement

`workspace_capacity_ids` overrides `domain_capacity_ids`, which overrides the required `capacity_id` fallback. Both maps are optional. Keys use configured domain slugs (including `it`) and workspace keys without the organization prefix (such as `sales-global-prod`). Project prod keys are valid only when their workspace is enabled.

```hcl
capacity_id = "11111111-1111-1111-1111-111111111111" # Default capacity
domain_capacity_ids = {
  sales = "22222222-2222-2222-2222-222222222222"
}
workspace_capacity_ids = {
  sales-global-prod = "33333333-3333-3333-3333-333333333333"
}
```

Replace the example IDs with existing Fabric capacity GUIDs known at plan time. Online plans check that each distinct target is visible and active. Review `workspace_inventory` for effective placement; `shared_capacity_id` has a value only when all workspaces use one capacity. No capacity is created, resized or purchased.

For an existing deployment, keep its state and review the plan for **in-place** capacity changes before applying. Pilot one non-production workspace first. Verify target capacity permissions and item compatibility; [non-Power BI Fabric items do not support cross-region migration](https://learn.microsoft.com/en-us/rest/api/fabric/core/workspaces/assign-to-capacity#limitations).

## Provision capacities in the same workflow

Use the same Terraform root and backend for capacities, domains and workspaces. The original workspace-only commands and `.tfvars` files still work without Azure capacity-management permissions. For new capacity creation, AzAPI manages the Azure resources and Terraform runs an internal read-only Azure CLI lookup through PowerShell 7.2+ (`pwsh` on `PATH`); there is no separate script to run.

Choose one sample variable file per environment:

| Scenario | Sample | Result |
| --- | --- | --- |
| Existing only | [`capacity.existing.tfvars.example`](capacity.existing.tfvars.example) | Reuse Fabric GUIDs at the default, domain, and workspace levels. |
| All new | [`capacity.new.tfvars.example`](capacity.new.tfvars.example) | Create a shared capacity, a Sales capacity, and a dedicated Sales Global Prod capacity. |
| Mixed | [`capacity.mixed.tfvars.example`](capacity.mixed.tfvars.example) | Reuse the shared capacity and create a Sales capacity; Sales Global Prod stays on the shared capacity. |

Copy the chosen sample to a private `.tfvars` file and replace its placeholder values. Don't load it alongside a `terraform.tfvars` or `*.auto.tfvars` file that sets conflicting capacity inputs: Terraform loads those automatically even with `-var-file`. If you prefer JSON, the [mixed JSON sample](capacity.tfvars.json.example) is still available.

```powershell
# From terraform/; sign in to the target tenant and replace the example values.
New-Item -ItemType Directory -Force .local
Copy-Item capacity.mixed.tfvars.example .local/sandbox.tfvars
terraform init -lockfile=readonly
terraform plan -var-file=".local/sandbox.tfvars" -out=".local/sandbox.tfplan"
terraform show ".local/sandbox.tfplan"
# Apply the reviewed plan only after approving any billable capacity changes.
terraform apply ".local/sandbox.tfplan"
```

In an alias-based file, define each `capacities` alias with either `existing_id` (a Fabric GUID) or `create` (`name`, `region`, paid `sku`, `admins`, optional `tags`). `capacity_placement` selects aliases under `default`, `domains`, and `workspaces`; the workspace override wins. Existing-only environments can use direct GUIDs as shown above, or use only existing aliases and omit `capacity_provisioning`. Do not mix alias keys with direct GUID input keys in one environment.

For create entries, supply `capacity_provisioning.subscription_id`, `resource_group_name`, and `tenant_id` for an **existing resource group** in the Fabric tenant. Check [Azure RBAC, provider registration, region availability and quota](https://learn.microsoft.com/en-us/fabric/enterprise/buy-capacity) before buying. Sign in with Azure CLI in that tenant using an identity that can list the resulting Fabric capacities; an OIDC-only provider configuration does not authenticate the lookup. Use approved capacity admins and cost-owner tags. Billing can begin before workspace deployment succeeds.

The plan shows both new Azure capacities and workspace changes. New Fabric GUIDs are unknown until apply. Terraform checks existing targets before buying, waits for each new capacity to become active, and matches it by Azure resource ID before creating or moving workspaces. A failed lookup stops dependent changes and does not roll back a capacity already created. After fixing access or waiting for propagation, make a **new plan** using the same state and inputs.

Keep the existing backend and state for each deployment. Managed capacities have `prevent_destroy`; in-place changes such as SKU and admin updates must be reviewed in the plan. Changing a managed alias to `existing_id` is an ownership change, not a way to bypass deletion protection. Reconcile ownership before applying, and do not retire a capacity without checking all assigned workspaces, including those managed elsewhere. If you already created a capacity using the previous two-root PR draft, transfer its ownership to `azapi_resource.capacity["<alias>"]` using a reviewed state removal and import; do not let two states manage the same capacity.

## State migration from the former flat layout

New deployments start directly in `terraform/`. If you already applied an earlier copy from the repository root, preserve that stack's state before running any plan or apply:

1. Stop other Terraform writers and securely back up the existing state and configuration. Move private input files (`terraform.tfvars` or `*.auto.tfvars`) and any enabled backend configuration into `terraform/`; these local files are not moved by the repository restructure.
2. **Local state:** move the existing `terraform.tfstate` and its backups (including `terraform.tfstate.backup`) from the repository root into `terraform/`. If you used named Terraform workspaces, also move `terraform.tfstate.d/` and reselect the same workspace after initialization. Do not initialize a new empty state for existing resources.
3. **Remote state:** reuse the **exact same backend, storage coordinates and key**, and the same Terraform workspace. Do not choose a new key for this directory relocation. Keep the existing backend configuration; if changing backends separately, use a reviewed state migration, not a fresh state.
4. Do not move or commit the old `.terraform/` directory: it is an ignored, disposable provider/module and backend metadata cache. Reinitialize from `terraform/` with `terraform init` (or `terraform init -backend-config=backend.hcl` for the configured backend), then select the existing workspace if applicable.
5. From `terraform/`, run `terraform plan` with the original inputs and inspect an expected **no-op plan before making any other changes**. Investigate every unexpected create, replacement, update or delete; do not apply it to work around missing state.

Moving the root module's directory does **not** change resource or module addresses: `fabric_domain.this[...]`, `module.workspace[...]` and their child resources retain their existing identities. No `moved` blocks or imports are needed solely for this directory move. Never manage the same resources from two stacks or states; stop using the former flat layout.

## Create or reuse groups

By default Terraform creates four **empty security groups per workspace**. Populate membership through your approved Entra access-governance process. Group ownership is not membership and does not by itself grant Fabric access.

To reuse groups, provide all four **distinct security-group object IDs** for the selected workspace:

```hcl
workspace_group_ids = {
  sales-global-dev = {
    admin       = "22222222-2222-2222-2222-222222222222"
    member      = "33333333-3333-3333-3333-333333333333"
    contributor = "44444444-4444-4444-4444-444444444444"
    viewer      = "55555555-5555-5555-5555-555555555555"
  }
}
```

Omitted workspaces create groups; supplied entries reuse IDs without managing the existing groups' names, owners or members. Confirm IDs identify security groups in the correct tenant and check transitive/nested membership before deployment. Never assign one group to multiple roles in a workspace; cross-workspace reuse is allowed but reduces isolation. Switching an existing workspace between created and reused groups requires a reviewed state/import migration, not merely a variable change.

## Validation and documentation

Run from `terraform/` (use `cd terraform` first if starting at the repository root):

```powershell
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
terraform-docs .
```

Tests use mocked Fabric and Entra providers: they verify topology, naming, group creation/reuse, capacity propagation and rejected inputs, but cannot prove tenant permissions, API behavior or monitoring coverage. Perform a reviewed sandbox-tenant plan/apply and access verification before customer production use. GitHub CI runs the same checks, checks generated documentation, uses no tenant credentials and cannot deploy.

Commit `.terraform.lock.hcl` and regenerate it deliberately when upgrading providers (`terraform init -upgrade`, then `terraform providers lock -platform=windows_amd64 -platform=linux_amd64`). Regenerate this Terraform root-module README and its child-module READMEs with `terraform-docs .` from `terraform/` after changing inputs/outputs; the repository overview is maintained separately.

## Production boundaries

Workspace and newly created group resources, plus domains, use `prevent_destroy`; it is a guardrail, **not a backup**. Removing their configuration/module can remove that protection. Do not remove/rekey domains, projects or modules without a state migration and impact review. Keep state backups and recovery runbooks. The deployment identity may retain creator-level workspace Admin access; the four group assignments are not an exhaustive access policy.

Separate dev/prod capacities/states, PIM/access reviews, tenant governance, networking/private access, item-level security, data classification, disaster recovery and content CI/CD are customer design decisions, not implemented controls. This repository does not enable tenant settings, buy licenses, configure deployment pipelines, install monitoring apps, or create ingestion pipelines. See the [repository license](../LICENSE) for redistribution terms.

## Terraform reference

<!-- BEGIN_TF_DOCS -->
## Requirements

| Name | Version |
|------|---------|
| <a name="requirement_terraform"></a> [terraform](#requirement\_terraform) | >= 1.9.0, < 2.0.0 |
| <a name="requirement_azapi"></a> [azapi](#requirement\_azapi) | ~> 2.8.0 |
| <a name="requirement_azuread"></a> [azuread](#requirement\_azuread) | ~> 3.10.0 |
| <a name="requirement_external"></a> [external](#requirement\_external) | ~> 2.3.0 |
| <a name="requirement_fabric"></a> [fabric](#requirement\_fabric) | ~> 1.16.0 |

## Providers

| Name | Version |
|------|---------|
| <a name="provider_azapi"></a> [azapi](#provider\_azapi) | 2.8.0 |
| <a name="provider_external"></a> [external](#provider\_external) | 2.3.5 |
| <a name="provider_fabric"></a> [fabric](#provider\_fabric) | 1.16.0 |

## Modules

| Name | Source | Version |
|------|--------|---------|
| <a name="module_workspace"></a> [workspace](#module\_workspace) | ./modules/workspace | n/a |

## Resources

| Name | Type |
|------|------|
| [azapi_resource.capacity](https://registry.terraform.io/providers/Azure/azapi/latest/docs/resources/resource) | resource |
| [fabric_domain.this](https://registry.terraform.io/providers/microsoft/fabric/latest/docs/resources/domain) | resource |
| [fabric_domain_workspace_assignments.this](https://registry.terraform.io/providers/microsoft/fabric/latest/docs/resources/domain_workspace_assignments) | resource |
| [external_external.fabric_capacity](https://registry.terraform.io/providers/hashicorp/external/latest/docs/data-sources/external) | data source |
| [fabric_capacity.target](https://registry.terraform.io/providers/microsoft/fabric/latest/docs/data-sources/capacity) | data source |

## Inputs

| Name | Description | Type | Default | Required |
|------|-------------|------|---------|:--------:|
| <a name="input_capacities"></a> [capacities](#input\_capacities) | Capacity aliases. Each entry supplies exactly one existing Fabric GUID or Azure creation specification. | <pre>map(object({<br/>    existing_id = optional(string)<br/>    create = optional(object({<br/>      name   = string<br/>      region = string<br/>      sku    = string<br/>      admins = set(string)<br/>      tags   = optional(map(string), {})<br/>    }))<br/>  }))</pre> | `{}` | no |
| <a name="input_capacity_id"></a> [capacity\_id](#input\_capacity\_id) | Default existing paid Fabric capacity GUID (not its Azure resource ID) for workspaces without an override. | `string` | `null` | no |
| <a name="input_capacity_placement"></a> [capacity\_placement](#input\_capacity\_placement) | Alias-based capacity placement. Workspace overrides win over domain overrides, then the default alias. | <pre>object({<br/>    default    = string<br/>    domains    = optional(map(string), {})<br/>    workspaces = optional(map(string), {})<br/>  })</pre> | `null` | no |
| <a name="input_capacity_provisioning"></a> [capacity\_provisioning](#input\_capacity\_provisioning) | Azure subscription, resource group and tenant for managed Fabric capacities. | <pre>object({<br/>    subscription_id     = string<br/>    resource_group_name = string<br/>    tenant_id           = string<br/>  })</pre> | `null` | no |
| <a name="input_domain_capacity_ids"></a> [domain\_capacity\_ids](#input\_domain\_capacity\_ids) | Optional existing Fabric capacity GUIDs by domain slug, including it. Workspace overrides take precedence. | `map(string)` | `{}` | no |
| <a name="input_domains"></a> [domains](#input\_domains) | Business domains keyed by stable lowercase slug; IT is managed separately. Each domain requires at least one project. Rendered domain names (organization prefix, hyphen and trimmed display name) must not exceed 40 characters. | <pre>map(object({<br/>    display_name = string<br/>    projects = map(object({<br/>      production_enabled = optional(bool, false)<br/>    }))<br/>  }))</pre> | <pre>{<br/>  "finance": {<br/>    "display_name": "Finance",<br/>    "projects": {<br/>      "project01": {}<br/>    }<br/>  },<br/>  "marketing": {<br/>    "display_name": "Marketing",<br/>    "projects": {<br/>      "project01": {}<br/>    }<br/>  },<br/>  "rnd": {<br/>    "display_name": "R&D",<br/>    "projects": {<br/>      "project01": {}<br/>    }<br/>  },<br/>  "sales": {<br/>    "display_name": "Sales",<br/>    "projects": {<br/>      "project01": {}<br/>    }<br/>  }<br/>}</pre> | no |
| <a name="input_group_owner_object_ids"></a> [group\_owner\_object\_ids](#input\_group\_owner\_object\_ids) | Owners of newly created groups. Empty defaults to the authenticated deployer's object ID; does not manage membership or existing groups. | `set(string)` | `[]` | no |
| <a name="input_organization_prefix"></a> [organization\_prefix](#input\_organization\_prefix) | Organization naming prefix: 2-24 lowercase letters/digits, beginning with a letter. | `string` | `"contoso"` | no |
| <a name="input_workspace_capacity_ids"></a> [workspace\_capacity\_ids](#input\_workspace\_capacity\_ids) | Optional existing Fabric capacity GUIDs by configured workspace key, overriding both the domain and default capacity. | `map(string)` | `{}` | no |
| <a name="input_workspace_group_ids"></a> [workspace\_group\_ids](#input\_workspace\_group\_ids) | Optional existing groups by workspace key (e.g. sales-global-dev). Each entry must supply all four lowercase role keys; omitted workspaces get new groups. | `map(map(string))` | `{}` | no |

## Outputs

| Name | Description |
|------|-------------|
| <a name="output_capacity_arm_ids"></a> [capacity\_arm\_ids](#output\_capacity\_arm\_ids) | Azure resource IDs of managed capacities keyed by alias. |
| <a name="output_domain_ids"></a> [domain\_ids](#output\_domain\_ids) | Fabric domain IDs keyed by stable domain slug. |
| <a name="output_shared_capacity_id"></a> [shared\_capacity\_id](#output\_shared\_capacity\_id) | Capacity used by all managed workspaces when they share one; null when capacities differ. |
| <a name="output_workspace_inventory"></a> [workspace\_inventory](#output\_workspace\_inventory) | Workspace inventory for access reviews and manual monitoring enrollment; no telemetry is enabled automatically. |
<!-- END_TF_DOCS -->
