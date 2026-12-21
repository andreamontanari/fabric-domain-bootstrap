mock_provider "fabric" {}
mock_provider "azuread" {}

run "new_workspace_groups" {
  command = plan

  module {
    source = "./modules/workspace"
  }

  variables {
    display_name           = "contoso-it-governance-dev"
    description            = "Test governance workspace"
    capacity_id            = "11111111-1111-1111-1111-111111111111"
    group_owner_object_ids = ["66666666-6666-6666-6666-666666666666"]
  }

  assert {
    condition     = fabric_workspace.this.capacity_id == var.capacity_id && length(azuread_group.role) == 4 && length(fabric_workspace_role_assignment.role) == 4
    error_message = "The module must assign the supplied shared capacity and create four groups and role assignments."
  }

  assert {
    condition = alltrue([
      for key, group in azuread_group.role :
      group.display_name == "sg-contoso-it-governance-dev-${key}" &&
      group.security_enabled &&
      group.owners == toset(var.group_owner_object_ids)
    ])
    error_message = "Created groups must use role-specific names, be security groups and retain explicit owners."
  }

  assert {
    condition = tomap({
      for key, assignment in fabric_workspace_role_assignment.role : key => assignment.role
      }) == tomap({
      admin = "Admin", member = "Member", contributor = "Contributor", viewer = "Viewer"
    }) && alltrue([for assignment in fabric_workspace_role_assignment.role : assignment.principal.type == "Group"])
    error_message = "Lowercase group keys must map to the exact Fabric roles with Group principals."
  }
}

run "existing_workspace_groups" {
  command = plan

  module {
    source = "./modules/workspace"
  }

  variables {
    display_name = "contoso-sales-global-dev"
    description  = "Test reuse workspace"
    capacity_id  = "11111111-1111-1111-1111-111111111111"
    existing_group_ids = {
      admin       = "22222222-2222-2222-2222-222222222222"
      member      = "33333333-3333-3333-3333-333333333333"
      contributor = "44444444-4444-4444-4444-444444444444"
      viewer      = "55555555-5555-5555-5555-555555555555"
    }
  }

  assert {
    condition     = length(azuread_group.role) == 0 && length(data.azuread_client_config.current) == 0 && length(fabric_workspace_role_assignment.role) == 4
    error_message = "Reuse mode must not create groups or query Graph for the caller."
  }

  assert {
    condition     = alltrue([for key, assignment in fabric_workspace_role_assignment.role : assignment.principal.id == var.existing_group_ids[key]]) && alltrue([for key, id in output.group_ids : id == var.existing_group_ids[key]])
    error_message = "Assignments and outputs must use the supplied group IDs."
  }
}
