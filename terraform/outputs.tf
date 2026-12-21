output "domain_ids" {
  description = "Fabric domain IDs keyed by stable domain slug."
  value       = { for key, domain in fabric_domain.this : key => domain.id }
}

output "workspace_inventory" {
  description = "Workspace inventory for access reviews and manual monitoring enrollment; no telemetry is enabled automatically."
  value = {
    for key, workspace in module.workspace : key => {
      id           = workspace.id
      display_name = workspace.display_name
      domain_id    = fabric_domain.this[local.workspaces[key].domain].id
      group_ids    = workspace.group_ids
      purpose      = local.workspaces[key].purpose
      environment  = local.workspaces[key].environment
    }
  }
}

output "shared_capacity_id" {
  description = "Existing capacity used by all managed workspaces."
  value       = var.capacity_id
}
