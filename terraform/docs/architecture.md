# Architecture

## Scope and boundaries

This bootstrap establishes Microsoft Fabric domains, workspaces, Microsoft Entra security groups, and workspace role assignments. It requires Terraform **>= 1.9** and was runtime-tested with **1.10.5**. Provider constraints are **Microsoft Fabric `~> 1.16.0`** and **AzureAD `~> 3.10.0`**; the committed lock file records selected versions and Windows/Linux checksums. Domain-to-workspace assignments require `preview = true` on the Fabric provider.

By default all workspaces share **one externally supplied Fabric capacity**. Optional [capacity overrides](../README.md#capacity-placement) place workspaces by domain or individually without changing their identities or domain memberships. The optional [capacity workflow](../README.md#provision-capacities-in-the-same-workflow) creates declared Azure capacities in the same Terraform state; existing capacities remain read-only. Confirm each target has sufficient headroom before deployment.

Domains are logical discovery and organizational labels, **not security boundaries**. Workspace roles and separately administered group membership control workspace access. Domain association does not replace authorization.

## Default topology

`organization_prefix` defaults to `contoso`. The default organization contains five domains and 16 workspaces:

| Domain display name | Workloads | Default environments | Workspaces |
| --- | --- | --- | ---: |
| `contoso-IT` | `governance`, `ingestion` | `dev`, `prod` for both | 4 |
| `contoso-Sales` | `global`, `project01` | Global: `dev`, `prod`; project: `dev` | 3 |
| `contoso-Finance` | `global`, `project01` | Global: `dev`, `prod`; project: `dev` | 3 |
| `contoso-Marketing` | `global`, `project01` | Global: `dev`, `prod`; project: `dev` | 3 |
| `contoso-R&D` | `global`, `project01` | Global: `dev`, `prod`; project: `dev` | 3 |
| **Total** | | | **16** |

```mermaid
flowchart TB
    ORG["Organization prefix: contoso"]
    ORG --> IT["Domain: contoso-IT"]
    ORG --> SALES["Domain: contoso-Sales"]
    ORG --> FIN["Domain: contoso-Finance"]
    ORG --> MKT["Domain: contoso-Marketing"]
    ORG --> RND["Domain: contoso-R&D (slug rnd)"]
    IT --> ITWS["governance-dev / governance-prod<br/>ingestion-dev / ingestion-prod"]
    SALES --> SWS["global-dev / global-prod<br/>project01-dev"]
    FIN --> FWS["global-dev / global-prod<br/>project01-dev"]
    MKT --> MWS["global-dev / global-prod<br/>project01-dev"]
    RND --> RWS["global-dev / global-prod<br/>project01-dev"]
    ITWS --> CAP["One existing Fabric capacity<br/>externally supplied GUID"]
    SWS --> CAP
    FWS --> CAP
    MWS --> CAP
    RWS --> CAP
    GROUPS["Each workspace: four Entra security groups<br/>Admin / Member / Contributor / Viewer"] -. "workspace role assignments" .-> ITWS
    GROUPS -.-> SWS
    GROUPS -.-> FWS
    GROUPS -.-> MWS
    GROUPS -.-> RWS
```

The diagram abbreviates workspace names; every workspace includes the organization and domain prefix.

[The Terraform variable example](../terraform.tfvars.example) matches the variable defaults: Sales `project01` has `production_enabled = false`, giving **16 workspaces and 64 security groups** in managed-group mode. Setting `production_enabled = true` for a project adds one workspace and four groups.

The root `domains` map contains **business domains only**, keyed by stable domain slugs. Each entry supplies `display_name` and a `projects` map whose values contain `production_enabled`. IT is fixed: governance and ingestion always have both environments. Every configured business domain gets global dev/prod; every configured project gets dev and optionally prod.

For example, the default Sales entry is:

```hcl
sales = {
  display_name = "Sales"
  projects = {
    project01 = {
      production_enabled = false
    }
  }
}
```

This is one entry inside `domains`, not a complete replacement for that map. Preserve other business entries unless their removal is intentional. Enabling production for one project adds one workspace and four role-group assignments; in managed-group mode it also creates four groups.

## Naming and stable identity

| Object | Convention | Example |
| --- | --- | --- |
| Workspace | `<org>-<domain>-<workload>-<env>` | `contoso-sales-global-dev` |
| R&D workspace | Use domain slug `rnd` | `contoso-rnd-project01-dev` |
| Security group | `sg-<workspace>-<lowercase role>` | `sg-contoso-sales-global-dev-admin` |
| Domain display name | `<org>-<display_name>` | `contoso-R&D` |
| Workspace state/inventory key | `<domain>-<workload>-<env>` | `sales-global-dev` |

The Fabric create-domain API limits each rendered domain name to **40 characters**, including the organization prefix, separating hyphen, and trimmed display name. The same limit includes the fixed `<org>-IT` domain. Domain labels retain their existing case and punctuation; workspace/domain slugs are unchanged.

Stable keys identify Terraform instances; display names are not substitutes for those keys. Organization-prefix changes, domain/project renames, rekeys, removal of map entries, or disabling project production can cause renames, replacement, or destruction. Inspect the actual plan rather than assuming a cosmetic edit is harmless. Plan reviewed state moves/imports for identity-preserving refactoring.

## Workspace authorization

Each workspace has exactly four configured group-to-role assignments:

| Fabric workspace role | Group suffix |
| --- | --- |
| Admin | `-admin` |
| Member | `-member` |
| Contributor | `-contributor` |
| Viewer | `-viewer` |

Choose one strategy **per workspace**:

1. **Managed groups:** Terraform creates all four Entra security groups and assigns them. Groups are empty by default.
2. **Existing groups:** Supply all four existing group object IDs. Terraform manages their workspace assignments, not their lifecycle or membership. Existing-ID assignment does not require a Microsoft Graph group lookup.

Workspaces may mix strategies across the organization, but a single workspace cannot partially reuse groups and partially create them. Validate existing IDs belong to the intended tenant and security groups before applying; assignment success alone is not an access review.

The default managed topology creates **16 × 4 = 64 security groups** and 64 group-role assignments. The copied example has the same counts. Reusing groups reduces the number of groups created by this stack; it does not reduce the four assignments per workspace. Reusing the same group across workspaces deliberately couples their access.

Group membership is administered separately. Empty groups grant no human access. The deploying identity remains the workspace creator Admin in addition to the declared groups; removing that creator assignment is out of scope. An all-empty-group deployment is therefore not a complete access handover.

## Environment and lifecycle limitations

Dev/prod separation here is by workspace and role assignment, not by compute. All workspaces share capacity resources, contention, and capacity-level operational risk. There is no dev/prod compute isolation or performance guarantee.

For stronger isolation, design separate stacks with distinct state and capacities, then explicitly plan ownership, migration, and cross-environment access. Do not have separate stacks concurrently own the same domain or other resource. This bootstrap does not include Fabric deployment pipelines, item promotion, lakehouses, notebooks, data ingestion jobs, or application data.

Child-resource destroy guards are defense in depth, not a deletion-proof boundary. Removing a module/configuration can remove its guard along with its resources. Protect changes through plan review, restricted apply permissions, state protection, and recovery procedures.

## Inventory and operational handoff

The root `workspace_inventory` output maps stable keys to:

```text
sales-global-dev -> {
  id, display_name, domain_id, group_ids, purpose, environment
}
```

These are the output's six fields; there is no separate domain-slug field. Use the actual output IDs for access handover, monitoring setup, and evidence collection; do not reconstruct GUIDs from names. Treat the inventory and Terraform artifacts as organizational information.

IT governance and ingestion workspaces reserve useful organizational landing zones; their names do **not** activate monitoring, create telemetry, or configure ingestion. Native Terraform provisioning of domains, workspaces, groups, and roles must not be mistaken for an operational monitoring deployment. See [Operations](operations.md) for the explicit post-deployment checklist and Microsoft-managed monitoring boundaries.
