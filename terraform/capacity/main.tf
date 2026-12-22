terraform {
  required_version = ">= 1.9.0, < 2.0.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.57.0"
    }
  }
}

variable "capacity_provisioning" {
  type = object({
    subscription_id     = string
    resource_group_name = string
    tenant_id           = string
  })
}

variable "creates" {
  type = map(object({
    name   = string
    region = string
    sku    = string
    admins = set(string)
    tags   = optional(map(string), {})
  }))

  validation {
    condition = try(alltrue([
      for spec in values(var.creates) :
      can(regex("^[a-z][a-z0-9]{2,62}$", spec.name)) &&
      can(regex("^[a-z][a-z0-9]+$", spec.region)) &&
      contains(["F2", "F4", "F8", "F16", "F32", "F64", "F128", "F256", "F512", "F1024", "F2048", "F4096", "F8192"], spec.sku) &&
      length(spec.admins) > 0 && alltrue([for admin in spec.admins : length(trimspace(admin)) > 0])
    ]) && length(distinct([for spec in values(var.creates) : spec.name])) == length(var.creates), false)
    error_message = "Use unique Azure capacity names, supported region codes and paid Fabric F SKUs, and at least one capacity admin."
  }
}

provider "azurerm" {
  features {}
  subscription_id                 = var.capacity_provisioning.subscription_id
  tenant_id                       = var.capacity_provisioning.tenant_id
  resource_provider_registrations = "none"
}

resource "azurerm_fabric_capacity" "this" {
  for_each = var.creates

  name                   = each.value.name
  location               = each.value.region
  resource_group_name    = var.capacity_provisioning.resource_group_name
  administration_members = each.value.admins
  tags                   = each.value.tags

  sku {
    name = each.value.sku
    tier = "Fabric"
  }

  lifecycle {
    prevent_destroy = true
  }
}

output "capacity_arm_ids" {
  description = "Azure resource IDs keyed by capacity alias (not Fabric GUIDs)."
  value       = { for alias, capacity in azurerm_fabric_capacity.this : alias => capacity.id }
}
