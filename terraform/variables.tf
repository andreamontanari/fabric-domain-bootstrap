variable "organization_prefix" {
  description = "Organization naming prefix: 2-24 lowercase letters/digits, beginning with a letter."
  type        = string
  default     = "contoso"
  nullable    = false

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,23}$", var.organization_prefix))
    error_message = "Use 2-24 lowercase letters/digits, starting with a letter."
  }
}

variable "capacity_id" {
  description = "Default existing paid Fabric capacity GUID (not its Azure resource ID) for workspaces without an override."
  type        = string
  nullable    = false

  validation {
    condition     = can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", var.capacity_id))
    error_message = "capacity_id must be a Fabric capacity GUID."
  }
}

variable "domain_capacity_ids" {
  description = "Optional existing Fabric capacity GUIDs by domain slug, including it. Workspace overrides take precedence."
  type        = map(string)
  default     = {}
  nullable    = false

  validation {
    condition     = alltrue([for key in keys(var.domain_capacity_ids) : contains(keys(local.domains), key)])
    error_message = "Every domain_capacity_ids key must identify a configured domain, such as it or sales."
  }

  validation {
    condition     = alltrue([for id in values(var.domain_capacity_ids) : can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))])
    error_message = "Every domain_capacity_ids value must be a Fabric capacity GUID."
  }
}

variable "workspace_capacity_ids" {
  description = "Optional existing Fabric capacity GUIDs by configured workspace key, overriding both the domain and default capacity."
  type        = map(string)
  default     = {}
  nullable    = false

  validation {
    condition     = alltrue([for key in keys(var.workspace_capacity_ids) : contains(keys(local.workspaces), key)])
    error_message = "Every workspace_capacity_ids key must identify a configured workspace, such as sales-global-dev or it-ingestion-prod."
  }

  validation {
    condition     = alltrue([for id in values(var.workspace_capacity_ids) : can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))])
    error_message = "Every workspace_capacity_ids value must be a Fabric capacity GUID."
  }
}

variable "domains" {
  description = "Business domains keyed by stable lowercase slug; IT is managed separately. Each domain requires at least one project. Rendered domain names (organization prefix, hyphen and trimmed display name) must not exceed 40 characters."
  type = map(object({
    display_name = string
    projects = map(object({
      production_enabled = optional(bool, false)
    }))
  }))
  nullable = false
  default = {
    sales = {
      display_name = "Sales"
      projects     = { project01 = {} }
    }
    finance = {
      display_name = "Finance"
      projects     = { project01 = {} }
    }
    marketing = {
      display_name = "Marketing"
      projects     = { project01 = {} }
    }
    rnd = {
      display_name = "R&D"
      projects     = { project01 = {} }
    }
  }

  validation {
    condition = length(var.domains) > 0 && length("${var.organization_prefix}-IT") <= 40 && alltrue([
      for slug, domain in var.domains :
      try(
        can(regex("^[a-z][a-z0-9]{1,23}$", slug)) && slug != "it" &&
        length(trimspace(domain.display_name)) > 0 && length("${var.organization_prefix}-${trimspace(domain.display_name)}") <= 40 &&
        length(domain.projects) > 0,
        false
      )
    ])
    error_message = "Supply at least one business domain; slugs must be 2-24 lowercase letters/digits, cannot be 'it', and each domain needs a nonempty display name and at least one project. Every rendered domain name (prefix, hyphen and trimmed display name), including IT, must be at most 40 characters."
  }

  validation {
    condition = try(alltrue(flatten([
      for domain in var.domains : [
        for slug, project in domain.projects :
        can(regex("^[a-z][a-z0-9]{1,31}$", slug)) && slug != "global" && project != null
      ]
    ])), false)
    error_message = "Projects must be non-null objects with slugs of 2-32 lowercase letters/digits, beginning with a letter and not 'global'."
  }

  validation {
    condition     = try(length(distinct([for domain in var.domains : lower(trimspace(domain.display_name))])) == length(var.domains), false)
    error_message = "Business domain display names must be unique (case-insensitive)."
  }

  validation {
    condition     = try(alltrue([for domain in var.domains : lower(trimspace(domain.display_name)) != "it"]), false)
    error_message = "The IT domain display name is reserved."
  }
}

variable "workspace_group_ids" {
  description = "Optional existing groups by workspace key (e.g. sales-global-dev). Each entry must supply all four lowercase role keys; omitted workspaces get new groups."
  type        = map(map(string))
  default     = {}
  nullable    = false

  validation {
    condition     = alltrue([for key in keys(var.workspace_group_ids) : contains(keys(local.workspaces), key)])
    error_message = "Every workspace_group_ids key must identify a configured workspace, such as sales-global-dev or it-ingestion-prod."
  }

  validation {
    condition = alltrue([
      for groups in var.workspace_group_ids :
      try(
        toset(keys(groups)) == toset(["admin", "member", "contributor", "viewer"]) &&
        alltrue([for id in values(groups) : can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))]) &&
        length(distinct([for id in values(groups) : lower(id)])) == 4,
        false
      )
    ])
    error_message = "Each supplied workspace must have four distinct Entra group GUIDs keyed admin, member, contributor and viewer. Omit an entry to create its groups."
  }
}

variable "group_owner_object_ids" {
  description = "Owners of newly created groups. Empty defaults to the authenticated deployer's object ID; does not manage membership or existing groups."
  type        = set(string)
  default     = []
  nullable    = false

  validation {
    condition     = alltrue([for id in var.group_owner_object_ids : can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))])
    error_message = "Group owner object IDs must be GUIDs."
  }
}
