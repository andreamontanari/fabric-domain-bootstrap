output "id" {
  description = "Fabric workspace GUID."
  value       = fabric_workspace.this.id
}

output "display_name" {
  description = "Fabric workspace display name."
  value       = fabric_workspace.this.display_name
}

output "group_ids" {
  description = "Group GUIDs keyed by lowercase workspace role."
  value       = local.group_ids
}

output "role_assignment_ids" {
  description = "Workspace role assignment IDs keyed by lowercase workspace role."
  value = {
    for role, assignment in fabric_workspace_role_assignment.role : role => assignment.id
  }
}
