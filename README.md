# Microsoft Fabric Domain Bootstrap

[![Terraform >= 1.9, < 2.0](https://img.shields.io/badge/Terraform-1.9%2B%2C%20%3C%202.0-844FBA.svg)](https://developer.hashicorp.com/terraform)
[![Python >= 3.11](https://img.shields.io/badge/Python-%3E%3D%203.11-3776AB.svg)](https://www.python.org/)

Bootstrap multiple Microsoft Fabric domains using Terraform or Python. Deploy development and production workspaces and Microsoft Entra security-group assignments on **existing capacities, new Azure Fabric capacities, or a mix**. Each tool works independently. Use a shared default or override placement by domain or workspace.

![Microsoft Fabric Domain Bootstrap with Terraform or Python: shared default capacity, domain overrides, and workspace overrides](./header_repository.png)

> [!IMPORTANT]
> Choose one option per deployment. Do not manage the same resources with both tools: they do not share state or provide automatic migration.

## 🚀 Quick Start

Choose the deployment option that fits the target environment:

| Option | Start here | Best for |
|---|---|---|
| **Terraform** | [terraform/README.md](terraform/README.md) | Teams that require declarative resources, dependency locking, remote state and Terraform planning. |
| **Python + REST APIs** | [python/README.md](python/README.md) | Teams that prefer JSON configuration, direct REST API reconciliation and an explicit, resumable inventory. |

### Choose Your Capacity Setup

| Setup | What the deployment does |
|---|---|
| **Existing capacities only** | Supply Fabric GUIDs as before, or give each existing GUID a configuration alias. No Azure capacity is purchased. |
| **New capacities only** | Declare the Azure capacities to create. The workflow provisions them first, then waits for their Fabric GUIDs and active status before deploying domains and workspaces. |
| **Mixed** | Use both types as placement targets. For example, keep a shared capacity and provision a dedicated capacity for Sales or for one production workspace. |

Use the [Terraform capacity workflow](terraform/README.md#provision-capacities-in-the-same-workflow) or the independent [Python capacity workflow](python/README.md#provision-capacities-in-the-same-workflow). Terraform uses one state and standard `terraform plan` and `terraform apply` commands for capacities, domains, workspaces, and access assignments. Review and approve any billable capacity creation before applying. Existing-capacity users can keep the quick starts below.

### Terraform

For an interactive evaluation, use Azure CLI with the intended tenant. For production, configure the [Azure Storage backend](terraform/README.md#quick-start-powershell) **before** initializing or applying.

```powershell
# From the repository root
Set-Location terraform
az login --tenant "<tenant-id>" --allow-no-subscriptions
$env:FABRIC_TENANT_ID = "<tenant-id>"
$env:ARM_TENANT_ID = "<tenant-id>"
Copy-Item terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars: set the real capacity GUID and review the topology.

# Local-state evaluation only
terraform init
terraform plan -out=bootstrap.tfplan
```

### Python

For an interactive evaluation, use Azure CLI with the tenant in `config.json`.

```powershell
# From the repository root
Set-Location python
python -m venv .venv
& .\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=:all: --editable .
Copy-Item config.example.json config.json
# Replace placeholder GUIDs in config.json and review the topology.

# Validate offline, then sign in for the live, read-only plan.
python -m fabric_bootstrap validate --config config.json
az login --tenant "<tenant-id-from-config>" --allow-no-subscriptions
python -m fabric_bootstrap plan --config config.json --state-file deployment-state.json
```

After reviewing the plan and obtaining approval, use the apply instructions in the selected guide. Terraform can apply the saved plan; Python checks live resources again at apply time.

## ✨ Key Features

### 🧱 Organizational Scaffolding

Provision IT governance and ingestion workspaces alongside business domains for Sales, Finance, Marketing, and R&D. IT and global workspaces get both `dev` and `prod`; each project starts with `dev` and can opt into `prod`.

### 🔐 Group-Based Access

Assign Entra security groups to the `Admin`, `Member`, `Contributor`, and `Viewer` roles on every workspace. For each workspace, create four groups or supply all four existing group IDs. Group membership is managed separately.

### 🏷️ Deterministic Naming

- **Workspace:** `<prefix>-<domain-slug>-<workload>-<dev|prod>`
- **Domain:** `<prefix>-<display-name>`, for example `contoso-R&D`
- **Security group:** `sg-<workspace-name>-<admin|member|contributor|viewer>`

Treat the prefix and map keys as deployment identities. Review migration before renaming resources, adopting existing resources, or changing the group or deployment strategy.

## 📚 Guides

| Guide | Description |
|---|---|
| [Deployment preconfiguration](docs/PRECONFIGURATION.md) | Choose local file paths, prepare private inputs, and follow the Terraform or Python setup. |
| [Terraform deployment](terraform/README.md) | Provider setup, backend configuration, plan/apply, and state migration. |
| [Python deployment](python/README.md) | Installation, authentication, REST planning, apply, and inventory recovery. |
| [Architecture and naming](terraform/docs/architecture.md) | Terraform topology, resource naming, and design decisions. |
| [Operations and monitoring](terraform/docs/operations.md) | Terraform permissions, production readiness, and monitoring guidance. |

## ⚙️ Configuration

| Setting | Terraform | Python |
|---|---|---|
| Configuration file | `terraform/terraform.tfvars` | `python/config.json` |
| Example file | [terraform/terraform.tfvars.example](terraform/terraform.tfvars.example) | [python/config.example.json](python/config.example.json) |
| Organization prefix | `organization_prefix` | `organization_prefix` |
| Direct GUID mode | `capacity_id`, `domain_capacity_ids`, `workspace_capacity_ids` | `capacity_id`, `domain_capacity_ids`, `workspace_capacity_ids` |
| Capacity provisioning examples | [Existing only](terraform/capacity.existing.tfvars.example) · [All new](terraform/capacity.new.tfvars.example) · [Mixed](terraform/capacity.mixed.tfvars.example) | [Capacity workflow config](python/config.capacity.example.json) |
| Entra tenant | Azure/Fabric provider credentials | Required `tenant_id` in JSON |
| Business domains | `domains` map | `domains` JSON object |
| Production workspace | Project `production_enabled = true` | Project `"production_enabled": true` |
| Existing role groups by workspace key (e.g. `sales-global-dev`) | `workspace_group_ids` | `workspace_group_ids` |
| Owners for new groups | `group_owner_object_ids` defaults to the authenticated deployer | Explicit `group_owner_object_ids` required whenever groups are created |

Omitting `domains` uses the default Sales, Finance, Marketing and R&D business domains. Supplying `domains` replaces the complete business-domain map instead of merging individual entries. IT governance and ingestion remain present in both environments.

Every business domain must contain at least one project. Fabric limits complete domain names to 40 characters.

## 🏗️ Architecture Notes

The default topology provisions **5 domains, 16 workspaces, and 64 group role assignments**, with **64 new security groups** if none are reused.

![Fabric topology and example capacity placement: IT, Finance, Marketing, and R&D use the shared default. Sales uses its domain capacity, except Sales Global Prod, which uses a dedicated workspace capacity.](docs/fabric-domain-workspace-topology.png)

*Example for Terraform or Python. Each capacity shown can be reused or provisioned before workspace deployment. Placement precedence is workspace override, then domain override, then shared default. Optional Project Prod workspaces are not part of the 16-workspace default.*

```text
Default placement: existing shared Fabric capacity (capacity_id)
|-- IT
|   |-- <prefix>-it-governance-dev / -prod
|   `-- <prefix>-it-ingestion-dev / -prod
|-- Sales
|-- Finance
|-- Marketing
`-- R&D (slug: rnd)

Each business domain:
|-- <prefix>-<domain>-global-dev / -prod
`-- <prefix>-<domain>-project01-dev [optional -prod]
```

Domains organize governance, not access. Workspace and item permissions control access. Workspaces on the same capacity share compute and can contend for resources. Capacity placement does not change domain membership or workspace role assignments.

### Workspace Role Assignments

![Workspace access example: contoso-sales-global-dev maps Admin, Member, Contributor, and Viewer to four distinct Entra security groups. The same mapping pattern repeats in every workspace.](docs/fabric-workspace-role-assignments.png)

Every Dev and Prod workspace follows this pattern: one group per role, named `sg-<workspace-name>-<role>` by default. The pattern repeats, not the group identities, unless you explicitly configure existing groups for reuse.

## 📦 Deployment Data

### Terraform State

Run Terraform from `terraform/`. A local evaluation uses `terraform/terraform.tfstate`; production deployments should use the supplied Azure Storage backend examples with private storage, encryption, recovery and access controls.

Protect state and plan files. They are sensitive operational data and must not be committed.

### Python Inventory

Run Python from `python/`. The `deployment-state.json` inventory records resource IDs and reconciliation bindings. It is not Terraform state and is not a distributed backend.

Preserve the inventory securely between runs, use one authoritative inventory per deployment and serialize deployments. Apply checkpoints successful operations atomically and retains data after partial failures.

Real configuration files, state and inventory files must not be committed. Use the [ignored local file conventions](docs/PRECONFIGURATION.md#local-file-conventions) for custom names.

## 🗂️ Repository Structure

```text
fabric-domain-bootstrap/
|-- README.md
|-- header_repository.png
|-- docs/
|-- .github/
|   `-- workflows/
|       `-- validate.yml
|-- terraform/
|   |-- README.md
|   |-- main.tf
|   |-- variables.tf
|   |-- outputs.tf
|   |-- terraform.tfvars.example
|   |-- backend.hcl.example
|   |-- backend.tf.example
|   |-- modules/workspace/
|   |-- tests/
|   `-- docs/
`-- python/
    |-- README.md
    |-- pyproject.toml
    |-- config.example.json
    |-- src/fabric_bootstrap/
    `-- tests/
```

## 📋 Prerequisites

### Terraform

- Terraform 1.9 or newer, below 2.0
- An active Fabric capacity GUID, or an approved Azure subscription and resource group for opt-in provisioning
- Fabric administrator, workspace creation and capacity assignment permissions
- Approved Fabric/Entra permissions for domains and security groups
- Terraform provider preview support enabled for domain workspace assignments
- `terraform-docs` 0.20.x for documentation generation

### Python

- Python 3.11 or newer
- Azure CLI for interactive authentication
- Fabric administrator and workspace creation permissions
- Microsoft Graph group discovery permissions, plus group creation and applicable owner-read permissions when creating groups
- An active Fabric capacity GUID, or an approved Azure subscription and resource group for opt-in provisioning

Both options require a deployment tenant and permissions appropriate to that tenant. Azure subscription Contributor rights do not by themselves authorize Fabric or Microsoft Graph operations.

## 🛡️ Production Boundaries

This repository provides an organizational foundation, not a complete enterprise landing zone.

It does not automatically configure:

- Tenant-wide monitoring
- Workspace monitoring source enrollment
- Capacity Metrics or Admin monitoring workspaces
- Group membership
- Private networking
- Data classification or information protection
- Item-level security
- Disaster recovery
- Deployment pipelines or content promotion
- Tenant policies or access reviews

The IT workspaces provide destinations for governance and ingestion solutions. Creating them does not install a pipeline or enable monitoring.

Assess whether production needs a separate capacity and deployment state; the default topology does not provide compute isolation. Copilot consumption metrics are not a complete AI audit.

Before customer production use:

1. Perform a reviewed deployment in a sandbox tenant.
2. Run a plan or live read-only reconciliation and inspect every change.
3. Verify idempotence on a second run.
4. Test representative users for each Fabric role.
5. Review monitoring, networking, backup and access-governance requirements separately.

Mocked tests cannot validate tenant permissions, API behavior, licensing or governance completeness.

## ✅ Validation

The [GitHub Actions validation workflow](.github/workflows/validate.yml) checks both options without cloud credentials or automatic apply. Run the relevant checks locally from the repository root:

### Terraform

```powershell
Set-Location terraform
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
terraform-docs .
```

Tests use mocked Fabric and Entra providers to verify topology, naming, group reuse, capacity propagation and rejected inputs.

### Python

```powershell
Set-Location python
python -m pip install --only-binary=:all: --editable ".[dev]"
python -m pip check
python -m ruff format --check .
python -m ruff check .
python -m unittest discover -s tests -v
python -m fabric_bootstrap validate --config config.example.json
```

CI also verifies that generated Terraform docs are up to date and runs Python checks on Windows and Linux with Python 3.11 and 3.13.

## 🤝 Contributing

Contributions should preserve the naming and topology contract shared by both deployment options.

Before submitting a change:

- Explain the scope and affected deployment option.
- Run the smallest relevant local validation suite.
- Review README and generated Terraform documentation changes.
- Do not include secrets, tokens, real tenant IDs, state, plans or inventory files.
- Use mocked provider or API tests; do not require live credentials for repository CI.
- Verify that Terraform and Python behavior remain aligned when shared topology or naming rules change.

## 🆘 Reporting Issues & Ideas

If the repository is hosted on GitHub with Issues enabled, use the **Issues** tab to report a bug, suggest an improvement, or flag outdated documentation. Include the deployment option, expected and actual behavior, and sanitized reproduction steps.

Never include credentials, access tokens, private tenant information or customer state in an issue.

## 📄 License

This project is distributed under the [MIT License](LICENSE).
