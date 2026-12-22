# Python and REST deployment

Deploy Microsoft Fabric Domain Bootstrap without Terraform. This option uses Microsoft Fabric REST APIs and Microsoft Graph, with a JSON desired configuration and a resumable local resource inventory.

**Choose either this option or [Terraform](../terraform/README.md) for a given deployment. Never run both against the same resources.** This is an organizational bootstrap, not a complete enterprise landing zone: monitoring enrollment, tenant policies, memberships, data workloads and content promotion remain separate.

## What it creates

Defaults match the Terraform option: five domains, 16 workspaces, four workspace role groups per workspace (64 new groups unless existing IDs are supplied), and 64 group role assignments.

```text
Existing shared capacity (capacity_id)
|-- IT
|   |-- <prefix>-it-governance-dev / -prod
|   `-- <prefix>-it-ingestion-dev / -prod
|-- Sales
|-- Finance
|-- Marketing
`-- R&D (slug rnd)
    Every business domain:
    |-- <prefix>-<domain>-global-dev / -prod
    `-- <prefix>-<domain>-project01-dev [optional -prod]
```

Workspaces: `<organization_prefix>-<domain-slug>-<workload>-<dev|prod>`.
Domains: `<organization_prefix>-<display_name>`, such as `contoso-R&D`.
Groups: `sg-<workspace-name>-<admin|member|contributor|viewer>`.
The four lowercase role keys map to Fabric `Admin`, `Member`, `Contributor`, `Viewer`.

Domains organize governance but **are not security boundaries**. Workspaces share one capacity by default, including dev and prod. Use capacity overrides where separate compute is needed. An IT ingestion workspace is provisioned, not an ingestion pipeline.

## Install

Use Python 3.11 or newer with `venv` and `pip`. Runtime package requirements are `requests>=2.32.3,<3` and `azure-identity>=1.19,<2`; the install command resolves them from `pyproject.toml`. Azure CLI is required only for the default authentication mode. See the [preconfiguration guide](../docs/PRECONFIGURATION.md) for private file paths. From the repository root in PowerShell:

```powershell
Set-Location python
python -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=:all: --editable .
Copy-Item config.example.json config.json
# Edit config.json before any online plan/apply.
```

If PowerShell activation is restricted, use `.\.venv\Scripts\python.exe` instead of `python`; there is no need to change your machine's execution policy.

The binary-only dependency flag avoids native cryptography builds, particularly on Windows ARM64. If no compatible wheel is available, use a supported Python/platform combination rather than installing system build tools merely for this template.

## Configuration

`config.example.json` contains the complete default topology and **placeholder GUIDs that must be replaced**. JSON is the only supported configuration format; comments are not allowed.

| Key | How to configure |
|---|---|
| `tenant_id` | Required Entra tenant GUID. Authenticate to this same tenant. |
| `capacity_id` | Required fallback: existing, active, paid Fabric capacity **GUID**, not its Azure ARM resource ID. No capacity is created or purchased. |
| `domain_capacity_ids` | Optional capacity GUIDs by configured domain slug, including `it`. |
| `workspace_capacity_ids` | Optional capacity GUIDs by configured workspace key, without the organization prefix. |
| `organization_prefix` | Defaults to `contoso`; 2-24 lowercase letters/digits, beginning with a letter. Treat it as a stable deployment identity. |
| `domains` | Optional map keyed by stable business-domain slugs. Omit for Sales, Finance, Marketing and R&D defaults. When provided, it **replaces**, rather than merges into, the default business map. IT is always added separately. |
| `domains.<slug>.display_name` | Human-readable label, such as `R&D`. The complete `<prefix>-<display_name>` domain name must fit Fabric's 40-character limit. Names must be unique ignoring case; IT is reserved. |
| `domains.<slug>.projects` | At least one project per business domain, keyed by stable project slug. Domain slugs are 2-24 lowercase letters/digits; project slugs are 2-32, beginning with a letter. Hyphens are not allowed within slugs; `global` is reserved for projects. |
| `production_enabled` | Boolean on each project, default `false`. `true` adds that project's production workspace and four role assignments/groups. Global and IT workspaces always have dev/prod. |
| `group_owner_object_ids` | GUID list of approved Entra users/service principals to own **new** groups. Required and nonempty whenever any workspace creates groups; unlike Terraform, Python does not infer a group owner from the caller. Ownership is not membership. |
| `workspace_group_ids` | Optional map from workspace key, e.g. `sales-global-dev`, to **all four distinct security-group GUIDs** keyed `admin`, `member`, `contributor`, `viewer`. Omitted workspaces create four groups. |

For example, this business-domain map keeps two domains, gives Sales two projects, and enables production for only one project:

```json
{
  "sales": {
    "display_name": "Sales",
    "projects": {
      "forecasting": { "production_enabled": true },
      "analytics": { "production_enabled": false }
    }
  },
  "rnd": {
    "display_name": "R&D",
    "projects": {
      "research01": { "production_enabled": false }
    }
  }
}
```

Place that object under the top-level `domains` key; it is not a complete configuration by itself.

Existing groups can be mixed with newly created groups **across workspaces**, not across the four roles in a single workspace:

```json
{
  "sales-global-dev": {
    "admin": "22222222-2222-2222-2222-222222222222",
    "member": "33333333-3333-3333-3333-333333333333",
    "contributor": "44444444-4444-4444-4444-444444444444",
    "viewer": "55555555-5555-5555-5555-555555555555"
  }
}
```

Place that object under `workspace_group_ids`. Existing groups retain their owners, names and membership. Cross-workspace group reuse is possible, but broadens access. Explicitly review transitive memberships. The tool does not populate any group or remove unrelated workspace permissions; the workspace creator can retain Admin access.

Unknown configuration keys and invalid types are rejected to prevent typos from silently changing the deployment.

### Capacity placement

Workspace overrides take precedence over domain overrides, then the required fallback. For example, add these maps to a private configuration to place Sales on one capacity and its Global Prod workspace on another:

```json
{
  "domain_capacity_ids": {"sales": "22222222-2222-2222-2222-222222222222"},
  "workspace_capacity_ids": {"sales-global-prod": "33333333-3333-3333-3333-333333333333"}
}
```

Use real GUIDs for existing capacities. `validate` lists the effective capacity of every workspace; online plan and apply check that each distinct target is visible and active. The plan reports current and target capacity IDs for existing workspaces that would move. Keep the existing inventory when changing placement; workspace IDs, domain membership and role assignments are not changed by a capacity-only update.

Pilot moves in non-production. The caller needs workspace Admin and target-capacity Contributor or Admin for [reassignment](https://learn.microsoft.com/en-us/rest/api/fabric/core/workspaces/assign-to-capacity); non-Power BI Fabric items cannot move across regions.

## Provision capacities in the same workflow

The Python CLI can provision Azure Fabric capacities without Terraform. Copy [the mixed example](config.capacity.example.json) to `.local/sandbox.json`, replace the placeholder values, and use the same commands and workspace inventory as before:

```powershell
python -m fabric_bootstrap validate --config .local/sandbox.json
python -m fabric_bootstrap plan --config .local/sandbox.json --state-file .local/sandbox-inventory.json
python -m fabric_bootstrap apply --config .local/sandbox.json --state-file .local/sandbox-inventory.json --approve-capacity-create
```

In alias mode, define each `capacities` entry with exactly one of `existing_id` (a Fabric GUID) or `create` (`name`, `region`, paid `sku`, `admins`, optional `tags`). `capacity_placement.default`, `.domains`, and `.workspaces` select aliases. Workspace overrides take precedence. For all-new, point the default at a create alias. For existing-only, omit `capacity_provisioning`; neither `plan` nor `apply` calls Azure Resource Manager. Do not mix alias keys with `capacity_id`, `domain_capacity_ids`, or `workspace_capacity_ids`.

For create entries, `capacity_provisioning` requires `subscription_id`, an existing `resource_group_name`, and a stable, environment-specific `deployment_id` GUID (generate it once, for example with `New-Guid`). The CLI records it on created capacities using a reserved Azure tag and refuses to adopt unowned capacities or update existing specifications. Keep that ID stable and serialize runs targeting the same environment and Azure resource names; the inventory lock protects only processes sharing that file. Do not run Terraform and Python against the same Azure capacity for creation.

Review [Azure RBAC, provider registration, region availability and quota](https://learn.microsoft.com/en-us/fabric/enterprise/buy-capacity), use approved admins and cost-owner tags, and grant Fabric visibility and assignment permissions. Azure Resource Manager and Fabric use distinct token audiences. Billing can begin before workspace deployment succeeds.

`plan` is read-only. It lists proposed capacity creates and marks unresolved workspace targets by alias. `apply` requires `--approve-capacity-create` only if a purchase is needed. It checks existing capacity and workspace discovery before purchase, waits for Azure provisioning and Fabric availability, then replans and applies workspace changes. If discovery exceeds the wait or a later step fails, rerun with the same configuration and inventory. The CLI reuses an already created, matching capacity and never resizes, pauses or deletes it.

## Authentication and permissions

For an interactive evaluation:

```powershell
az login --tenant "<tenant-id-from-config>" --allow-no-subscriptions
```

The default credential is Azure CLI, bound to the configured tenant. This option uses public-cloud Fabric and Microsoft Graph endpoints, which require tokens for **different audiences**; the tool acquires each separately. Azure subscription Contributor rights alone do not authorize Fabric domain administration or Microsoft Graph group management.

Arrange these approvals before an online plan/apply:

- Fabric administrator authority for domain administration, workspace creation permission, capacity Contributor/Admin permission and the appropriate Fabric API/admin API service-principal tenant settings for unattended identities.
- For delegated capacity preflight, grant `Capacity.Read.All` or `Capacity.ReadWrite.All` as required by [Get Capacity](https://learn.microsoft.com/en-us/rest/api/fabric/core/capacities/get-capacity).
- Workspace Admin authority to grant all four roles. The creator normally obtains Admin access to newly created workspaces; existing/adopted workspaces require appropriate existing access.
- For Graph group discovery/validation (even with only reused groups), approve group read, for example `Group.Read.All`. For create, [Graph documents](https://learn.microsoft.com/en-us/graph/api/group-post-groups?view=graph-rest-1.0#permissions) delegated `Group.ReadWrite.All` or application `Group.Create` with admin consent. `Group.Create` alone does not cover discovery. For delegated use, the signed-in user also needs authority to create groups in the tenant.
- Owner object IDs must identify valid, approved owners in the same tenant. With application `Group.Create`, also approve `User.Read.All` when binding user owners or `Application.Read.All` for other service principals (`Directory.Read.All` covers either). Avoid blanket directory write permissions. Supply ordinary security groups, not role-assignable groups unless deliberately designed and separately authorized.

For a runner with workload identity federation:

```powershell
$env:AZURE_TENANT_ID = "<same-tenant-as-config>"
$env:AZURE_CLIENT_ID = "<approved-application-client-id>"
$env:AZURE_FEDERATED_TOKEN_FILE = "<path-to-short-lived-federated-token-file>"
python -m fabric_bootstrap plan --config config.json --state-file deployment-state.json --auth workload-identity
```

Provision an approved Entra application and federated credential matching the runner's issuer, subject and audience (`api://AzureADTokenExchange`). The runner must deliver a valid short-lived token file readable by the process; `AZURE_FEDERATED_TOKEN_FILE` points to it, not to the token text. GitHub Actions' `id-token: write` alone does not populate that file. Set the variables in the same shell or inject them into the runner's environment; Python does not load a `.env` file. No client-secret auth mode is implemented. The supplied workflow runs offline tests only; it has no deployment identity or automatic apply.

## Validate, plan, apply

```powershell
# Offline: checks configuration and prints the desired topology. No Azure credentials needed.
python -m fabric_bootstrap validate --config config.json

# Online, read-only: inspect live resources and report proposed reconciliation.
python -m fabric_bootstrap plan --config config.json --state-file deployment-state.json

# Online: create/update after reviewing the plan and obtaining approval.
python -m fabric_bootstrap apply --config config.json --state-file deployment-state.json
```

For automation, append `--auth workload-identity` to both the online `plan` and `apply` commands. Offline `validate` needs neither auth mode. The installed `fabric-bootstrap` command provides the same interface. Plans are advisory, not signed/saved executable plans: apply reads current resources again, so review concurrent changes and use a controlled deployment window.

Name collisions are errors by default. To deliberately take management of matching, uniquely identified existing resources, first inspect the tenant, ownership and ACLs, then use:

```powershell
python -m fabric_bootstrap plan --config config.json --state-file deployment-state.json --adopt-existing
python -m fabric_bootstrap apply --config config.json --state-file deployment-state.json --adopt-existing
```

Adoption is **not** a migration from Terraform state. Do not use it while Terraform still manages those objects. Ambiguous names, stale IDs, wrong tenants, or unapproved changes must be resolved rather than silently ignored.

## Inventory, recovery and lifecycle

There is **no Terraform state**. `--state-file` defaults to `deployment-state.json` in the current working directory. It records deployment bindings and resource IDs for reconciliation and recovery, not credentials. Apply checkpoints successful operations atomically and takes an exclusive local lock.

Protect and back up the inventory as operationally sensitive data. It is not a distributed backend or a replacement for remote Terraform locking. Use one controlled runner and one authoritative inventory per deployment; different state paths or independent runners are **not** mutually locked. Persist the inventory securely between pipeline runs. Real config and default inventory files are ignored by Git; custom paths need equivalent protection.

After failure, retain the inventory, inspect the reported API error and rerun with the same configuration/state after resolving the cause. Never delete the inventory just to bypass an error. If a create request times out, the service may already have created the object: the tool does not blindly repeat unsafe creates. Verify the live resource and explicitly adopt it if appropriate. Remove a stale lock only after confirming its owning run is no longer active.

There are **no automatic delete operations** and no Terraform-style rollback or `prevent_destroy`. Removed keys, prefix/tenant changes, stale references and migration scenarios require deliberate operator review; this tool must not be used to silently abandon or reassign a production estate. Changes to group provisioning strategy also require a reviewed migration. API changes are not transactional across Graph and Fabric; partial completion is possible.

## Monitoring and production scope

Creating IT workspaces does not activate tenant-wide monitoring. Enroll supported source workspaces individually for workspace monitoring, review same-region destination requirements, and explicitly configure retention, sensitive-log access and capacity costs.

The Capacity Metrics app creates its own workspace when installed by a capacity administrator. Admin monitoring is a separate Microsoft-managed workspace. Neither is silently installed or substituted by these IT workspaces. Copilot consumption metrics are not a complete AI audit; Purview/Data Agent audit capabilities and tenant policy need separate design and approval.

Before customer production use, perform a reviewed sandbox-tenant plan/apply, rerun it to verify idempotence, check access with representative users in each role, and verify monitoring enrollment separately. Mocked tests cannot validate actual tenant permissions, API behavior, licensing or governance completeness. Private networking, classification, PIM/access reviews, backups/recovery and content CI/CD remain customer workstreams.

## Development checks

```powershell
python -m pip install --only-binary=:all: --editable ".[dev]"
python -m pip check
python -m ruff format --check .
python -m ruff check .
python -m unittest discover -s tests -v
python -m fabric_bootstrap validate --config config.example.json
```

## Official references

- [Fabric create domain API](https://learn.microsoft.com/en-us/rest/api/fabric/admin/domains/create-domain)
- [Fabric create workspace API](https://learn.microsoft.com/en-us/rest/api/fabric/core/workspaces/create-workspace)
- [Fabric domain workspace assignment API](https://learn.microsoft.com/en-us/rest/api/fabric/admin/domains/assign-domain-workspaces-by-ids)
- [Fabric workspace role assignments](https://learn.microsoft.com/en-us/rest/api/fabric/core/workspaces/add-workspace-role-assignment)
- [Microsoft Graph create group](https://learn.microsoft.com/en-us/graph/api/group-post-groups?view=graph-rest-1.0)
- [Workspace monitoring setup](https://learn.microsoft.com/en-us/fabric/fundamentals/enable-workspace-monitoring)
- [Capacity Metrics app installation](https://learn.microsoft.com/en-us/fabric/enterprise/metrics-app-install)
- [Admin monitoring workspace](https://learn.microsoft.com/en-us/fabric/admin/monitoring-workspace)
