locals {
  roles = {
    admin       = "Admin"
    member      = "Member"
    contributor = "Contributor"
    viewer      = "Viewer"
  }

  create_groups = length(var.existing_group_ids) == 0
  group_owners = local.create_groups && length(var.group_owner_object_ids) == 0 ? toset([
    data.azuread_client_config.current[0].object_id
  ]) : var.group_owner_object_ids
  group_ids = local.create_groups ? {
    for role, group in azuread_group.role : role => group.object_id
  } : var.existing_group_ids
}

data "azuread_client_config" "current" {
  count = local.create_groups && length(var.group_owner_object_ids) == 0 ? 1 : 0
}

resource "azuread_group" "role" {
  for_each = local.create_groups ? local.roles : {}

  display_name            = "${var.group_name_prefix}-${var.display_name}-${each.key}"
  owners                  = local.group_owners
  security_enabled        = true
  mail_enabled            = false
  prevent_duplicate_names = true

  lifecycle {
    prevent_destroy = true
  }
}

resource "fabric_workspace" "this" {
  display_name = var.display_name
  description  = var.description
  capacity_id  = var.capacity_id

  lifecycle {
    prevent_destroy = true
  }
}

resource "fabric_workspace_role_assignment" "role" {
  for_each = local.roles

  workspace_id = fabric_workspace.this.id
  principal = {
    id   = local.group_ids[each.key]
    type = "Group"
  }
  role = each.value
}
