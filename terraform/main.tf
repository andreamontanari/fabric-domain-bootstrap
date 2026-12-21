locals {
  domains = merge(
    { it = { display_name = "IT" } },
    { for key, domain in var.domains : key => { display_name = trimspace(domain.display_name) } }
  )

  it_workspaces = {
    for pair in setproduct(["governance", "ingestion"], ["dev", "prod"]) :
    "it-${pair[0]}-${pair[1]}" => {
      domain      = "it"
      purpose     = pair[0]
      environment = pair[1]
    }
  }

  global_workspaces = {
    for pair in setproduct(keys(var.domains), ["dev", "prod"]) :
    "${pair[0]}-global-${pair[1]}" => {
      domain      = pair[0]
      purpose     = "global"
      environment = pair[1]
    }
  }

  project_workspace_list = flatten([
    for domain_key, domain in var.domains : [
      for project_key, project in domain.projects : [
        for environment in(project.production_enabled ? ["dev", "prod"] : ["dev"]) : {
          key         = "${domain_key}-${project_key}-${environment}"
          domain      = domain_key
          purpose     = project_key
          environment = environment
        }
      ]
    ]
  ])

  workspaces = merge(
    local.it_workspaces,
    local.global_workspaces,
    { for workspace in local.project_workspace_list : workspace.key => {
      domain      = workspace.domain
      purpose     = workspace.purpose
      environment = workspace.environment
    } }
  )
}

resource "fabric_domain" "this" {
  for_each = local.domains

  display_name = "${var.organization_prefix}-${each.value.display_name}"
  description  = "Organizational domain managed by the Fabric bootstrap template."

  lifecycle {
    prevent_destroy = true
  }
}

module "workspace" {
  source   = "./modules/workspace"
  for_each = local.workspaces

  display_name           = "${var.organization_prefix}-${each.key}"
  description            = "${each.value.domain} / ${each.value.purpose} / ${each.value.environment}. Managed by Terraform."
  capacity_id            = var.capacity_id
  existing_group_ids     = lookup(var.workspace_group_ids, each.key, {})
  group_owner_object_ids = var.group_owner_object_ids
}

resource "fabric_domain_workspace_assignments" "this" {
  for_each = local.domains

  domain_id = fabric_domain.this[each.key].id
  workspace_ids = [
    for key, workspace in module.workspace : workspace.id
    if local.workspaces[key].domain == each.key
  ]
}
