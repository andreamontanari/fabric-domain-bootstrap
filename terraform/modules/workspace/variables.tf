variable "display_name" {
  description = "Display name of the Fabric workspace."
  type        = string
  nullable    = false
}

variable "description" {
  description = "Description of the Fabric workspace."
  type        = string
  nullable    = false
}

variable "capacity_id" {
  description = "GUID of the existing Fabric capacity assigned to the workspace."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.capacity_id))
    error_message = "capacity_id must be a GUID."
  }
}

variable "existing_group_ids" {
  description = "Existing group GUIDs keyed by admin, member, contributor, and viewer; empty creates all four groups."
  type        = map(string)
  default     = {}
  nullable    = false

  validation {
    condition = length(var.existing_group_ids) == 0 || toset(keys(var.existing_group_ids)) == toset([
      "admin", "member", "contributor", "viewer"
    ])
    error_message = "existing_group_ids must be empty or contain exactly the lowercase keys admin, member, contributor, and viewer."
  }

  validation {
    condition = alltrue([
      for id in values(var.existing_group_ids) :
      can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", id))
    ])
    error_message = "Every existing_group_ids value must be a GUID."
  }

  validation {
    condition = try(length(distinct([
      for id in values(var.existing_group_ids) : lower(id)
    ])) == length(var.existing_group_ids), false)
    error_message = "existing_group_ids must use distinct group GUIDs for each role, ignoring case."
  }
}

variable "group_name_prefix" {
  description = "Prefix for created group names, formatted as prefix-workspace-role."
  type        = string
  default     = "sg"
  nullable    = false
}

variable "group_owner_object_ids" {
  description = "Owner object GUIDs for created groups; empty uses the current AzureAD principal. Ignored when reusing groups."
  type        = set(string)
  default     = []
  nullable    = false

  validation {
    condition = alltrue([
      for id in var.group_owner_object_ids :
      can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", id))
    ])
    error_message = "Every group_owner_object_ids value must be a GUID."
  }
}
