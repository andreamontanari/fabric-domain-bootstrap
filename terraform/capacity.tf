variable "capacity_provisioning" {
  description = "Azure subscription, resource group and tenant for managed Fabric capacities."
  type = object({
    subscription_id     = string
    resource_group_name = string
    tenant_id           = string
  })
  default = null

  validation {
    condition = length(local.creates) == 0 ? var.capacity_provisioning == null : try(
      can(regex(local.guid_pattern, var.capacity_provisioning.subscription_id)) &&
      can(regex(local.guid_pattern, var.capacity_provisioning.tenant_id)) &&
      can(regex("^[0-9A-Za-z_().-]{1,90}$", var.capacity_provisioning.resource_group_name)) &&
      !endswith(var.capacity_provisioning.resource_group_name, "."),
      false
    )
    error_message = "New capacities require an Azure subscription ID, tenant ID, and existing resource group. Omit capacity_provisioning for existing-only placements."
  }
}

variable "capacities" {
  description = "Capacity aliases. Each entry supplies exactly one existing Fabric GUID or Azure creation specification."
  type = map(object({
    existing_id = optional(string)
    create = optional(object({
      name   = string
      region = string
      sku    = string
      admins = set(string)
      tags   = optional(map(string), {})
    }))
  }))
  default  = {}
  nullable = false

  validation {
    condition = alltrue([
      for alias, entry in var.capacities : try(
        can(regex("^[a-z][a-z0-9_-]{0,62}$", alias)) &&
        (entry.create == null ? can(regex(local.guid_pattern, entry.existing_id)) :
          entry.existing_id == null &&
          can(regex("^[a-z][a-z0-9]{2,62}$", entry.create.name)) &&
          can(regex("^[a-z][a-z0-9]+$", entry.create.region)) &&
          contains(["F2", "F4", "F8", "F16", "F32", "F64", "F128", "F256", "F512", "F1024", "F2048"], entry.create.sku) &&
          length(entry.create.admins) > 0 &&
          alltrue([for admin in entry.create.admins : length(trimspace(admin)) > 0])
        ),
        false
      )
      ]) && try(
      length(distinct([for entry in values(var.capacities) : entry.create.name if entry.create != null])) ==
      length([for entry in values(var.capacities) : entry.create if entry.create != null]),
      false
    )
    error_message = "Supply a valid alias with exactly one existing Fabric GUID or a create specification with a unique Azure name, region code, supported paid SKU (F2 through F2048) and admins."
  }
}

variable "capacity_placement" {
  description = "Alias-based capacity placement. Workspace overrides win over domain overrides, then the default alias."
  type = object({
    default    = string
    domains    = optional(map(string), {})
    workspaces = optional(map(string), {})
  })
  default = null

  validation {
    condition = var.capacity_placement == null ? length(var.capacities) == 0 && var.capacity_id != null : try(
      var.capacity_id == null && length(var.domain_capacity_ids) == 0 && length(var.workspace_capacity_ids) == 0 &&
      contains(keys(var.capacities), var.capacity_placement.default) &&
      alltrue([for key, alias in var.capacity_placement.domains : contains(keys(local.domains), key) && contains(keys(var.capacities), alias)]) &&
      alltrue([for key, alias in var.capacity_placement.workspaces : contains(keys(local.workspaces), key) && contains(keys(var.capacities), alias)]) &&
      alltrue([for alias in keys(local.creates) : contains([
        for key, workspace in local.workspaces :
        lookup(var.capacity_placement.workspaces, key, lookup(var.capacity_placement.domains, workspace.domain, var.capacity_placement.default))
      ], alias)]),
      false
    )
    error_message = "Use either direct GUIDs or alias placement. Alias mode requires configured domain/workspace keys, declared aliases, and at least one effective workspace per new capacity."
  }
}

locals {
  guid_pattern = "(?i)^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"
  creates      = { for alias, entry in var.capacities : alias => entry.create if try(entry.create != null, false) }
  workspace_capacity_aliases = var.capacity_placement == null ? {} : {
    for key, workspace in local.workspaces : key => lookup(
      var.capacity_placement.workspaces, key, lookup(var.capacity_placement.domains, workspace.domain, var.capacity_placement.default)
    )
  }
  existing_capacity_ids = var.capacity_placement == null ? toset(compact(values(local.direct_capacity_ids))) : toset(compact([
    for alias in values(local.workspace_capacity_aliases) : try(lower(var.capacities[alias].existing_id), null)
  ]))
}

provider "azapi" {
  subscription_id            = try(var.capacity_provisioning.subscription_id, null)
  tenant_id                  = try(var.capacity_provisioning.tenant_id, null)
  skip_provider_registration = true
}

resource "azapi_resource" "capacity" {
  for_each = local.creates

  type      = "Microsoft.Fabric/capacities@2023-11-01"
  name      = each.value.name
  location  = each.value.region
  parent_id = try("/subscriptions/${var.capacity_provisioning.subscription_id}/resourceGroups/${var.capacity_provisioning.resource_group_name}", null)
  tags      = each.value.tags
  body = {
    sku        = { name = each.value.sku, tier = "Fabric" }
    properties = { administration = { members = sort(tolist(each.value.admins)) } }
  }

  lifecycle {
    prevent_destroy = true
  }

  depends_on = [data.fabric_capacity.target]
}

data "external" "fabric_capacity" {
  for_each = local.creates
  program  = ["pwsh", "-NoProfile", "-NonInteractive", "-File", "${path.module}/Resolve-FabricCapacity.ps1"]

  query = {
    arm_id    = azapi_resource.capacity[each.key].id
    tenant_id = try(var.capacity_provisioning.tenant_id, null)
  }

  lifecycle {
    postcondition {
      condition     = can(regex(local.guid_pattern, self.result.fabric_id))
      error_message = "The Fabric capacity resolver must return a valid GUID for ${each.key}."
    }
  }
}

output "capacity_arm_ids" {
  description = "Azure resource IDs of managed capacities keyed by alias."
  value       = { for alias, capacity in azapi_resource.capacity : alias => capacity.id }
}
