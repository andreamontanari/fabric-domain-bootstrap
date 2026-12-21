# Fabric workspace

Creates one capacity-backed Fabric workspace and assigns four Microsoft Entra
security groups to the Admin, Member, Contributor, and Viewer roles. Configure
the Fabric and AzureAD providers in the calling root module, not here.

- Provide `display_name`, `description`, and an existing Fabric `capacity_id` GUID.
- Leave `existing_group_ids` empty to create all four security groups, named
  `<group_name_prefix>-<display_name>-<lowercase-role>` (prefix defaults to `sg`).
  Created groups use explicit `group_owner_object_ids`, or the current AzureAD
  principal when the owner set is empty. Duplicate group names are rejected.
- To reuse groups, provide distinct GUIDs (ignoring case) for exactly `admin`,
  `member`, `contributor`, and `viewer`. The module neither looks up nor manages
  these existing groups; group naming and ownership inputs have no effect in
  this mode.
- No group memberships or domain assignments are managed. Domain assignment
  belongs to the calling root module.

## Destruction safety

The workspace and created groups have `lifecycle.prevent_destroy = true`.
Intentional destruction or replacement requires an explicit configuration edit
to remove or disable that protection first. Switching from created to existing
groups also attempts to destroy managed groups and is therefore blocked.
**Removing the module block removes its lifecycle protection**; back up Terraform
state and review the plan before any removal, migration, or intentional destroy.
Role assignments do not have destruction protection.

<!-- BEGIN_TF_DOCS -->
## Requirements

| Name | Version |
|------|---------|
| <a name="requirement_terraform"></a> [terraform](#requirement\_terraform) | >= 1.9.0, < 2.0.0 |
| <a name="requirement_azuread"></a> [azuread](#requirement\_azuread) | ~> 3.10.0 |
| <a name="requirement_fabric"></a> [fabric](#requirement\_fabric) | ~> 1.15.1 |

## Providers

| Name | Version |
|------|---------|
| <a name="provider_azuread"></a> [azuread](#provider\_azuread) | ~> 3.10.0 |
| <a name="provider_fabric"></a> [fabric](#provider\_fabric) | ~> 1.15.1 |

## Modules

No modules.

## Resources

| Name | Type |
|------|------|
| [azuread_group.role](https://registry.terraform.io/providers/hashicorp/azuread/latest/docs/resources/group) | resource |
| [fabric_workspace.this](https://registry.terraform.io/providers/microsoft/fabric/latest/docs/resources/workspace) | resource |
| [fabric_workspace_role_assignment.role](https://registry.terraform.io/providers/microsoft/fabric/latest/docs/resources/workspace_role_assignment) | resource |
| [azuread_client_config.current](https://registry.terraform.io/providers/hashicorp/azuread/latest/docs/data-sources/client_config) | data source |

## Inputs

| Name | Description | Type | Default | Required |
|------|-------------|------|---------|:--------:|
| <a name="input_capacity_id"></a> [capacity\_id](#input\_capacity\_id) | GUID of the existing Fabric capacity assigned to the workspace. | `string` | n/a | yes |
| <a name="input_description"></a> [description](#input\_description) | Description of the Fabric workspace. | `string` | n/a | yes |
| <a name="input_display_name"></a> [display\_name](#input\_display\_name) | Display name of the Fabric workspace. | `string` | n/a | yes |
| <a name="input_existing_group_ids"></a> [existing\_group\_ids](#input\_existing\_group\_ids) | Existing group GUIDs keyed by admin, member, contributor, and viewer; empty creates all four groups. | `map(string)` | `{}` | no |
| <a name="input_group_name_prefix"></a> [group\_name\_prefix](#input\_group\_name\_prefix) | Prefix for created group names, formatted as prefix-workspace-role. | `string` | `"sg"` | no |
| <a name="input_group_owner_object_ids"></a> [group\_owner\_object\_ids](#input\_group\_owner\_object\_ids) | Owner object GUIDs for created groups; empty uses the current AzureAD principal. Ignored when reusing groups. | `set(string)` | `[]` | no |

## Outputs

| Name | Description |
|------|-------------|
| <a name="output_display_name"></a> [display\_name](#output\_display\_name) | Fabric workspace display name. |
| <a name="output_group_ids"></a> [group\_ids](#output\_group\_ids) | Group GUIDs keyed by lowercase workspace role. |
| <a name="output_id"></a> [id](#output\_id) | Fabric workspace GUID. |
| <a name="output_role_assignment_ids"></a> [role\_assignment\_ids](#output\_role\_assignment\_ids) | Workspace role assignment IDs keyed by lowercase workspace role. |
<!-- END_TF_DOCS -->
