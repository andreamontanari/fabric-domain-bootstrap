mock_provider "fabric" {
  mock_data "fabric_capacity" {
    defaults = {
      state = "Active"
    }
  }
}
mock_provider "azuread" {
  mock_data "azuread_client_config" {
    defaults = {
      object_id = "66666666-6666-6666-6666-666666666666"
    }
  }
}

variables {
  capacity_id = "11111111-1111-1111-1111-111111111111"
}

run "default_topology" {
  command = plan

  assert {
    condition     = length(fabric_domain.this) == 5 && length(module.workspace) == 16
    error_message = "Defaults must create five domains and 16 workspaces."
  }

  assert {
    condition = toset(keys(module.workspace)) == toset([
      "it-governance-dev", "it-governance-prod", "it-ingestion-dev", "it-ingestion-prod",
      "sales-global-dev", "sales-global-prod", "sales-project01-dev",
      "finance-global-dev", "finance-global-prod", "finance-project01-dev",
      "marketing-global-dev", "marketing-global-prod", "marketing-project01-dev",
      "rnd-global-dev", "rnd-global-prod", "rnd-project01-dev"
    ])
    error_message = "IT requires two workloads in both environments; business domains need global dev/prod and project dev."
  }

  assert {
    condition     = alltrue([for key, workspace in module.workspace : workspace.display_name == "contoso-${key}" && length(workspace.group_ids) == 4])
    error_message = "Every workspace must use the naming convention and expose four role groups."
  }

  assert {
    condition     = fabric_domain.this["rnd"].display_name == "contoso-R&D"
    error_message = "R&D must retain its human-readable domain label and safe rnd slug."
  }

  assert {
    condition     = alltrue([for workspace in output.workspace_inventory : workspace.capacity_id == var.capacity_id]) && output.shared_capacity_id == var.capacity_id
    error_message = "Legacy configurations must put every workspace on the default capacity."
  }
}

run "mixed_capacity_placement" {
  command = plan

  variables {
    domain_capacity_ids = {
      it    = "22222222-2222-2222-2222-222222222222"
      sales = "33333333-3333-3333-3333-333333333333"
    }
    workspace_capacity_ids = {
      sales-global-prod   = "AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"
      finance-global-prod = "22222222-2222-2222-2222-222222222222"
    }
  }

  assert {
    condition = (
      output.workspace_inventory["it-governance-prod"].capacity_id == var.domain_capacity_ids["it"] &&
      output.workspace_inventory["sales-project01-dev"].capacity_id == var.domain_capacity_ids["sales"] &&
      output.workspace_inventory["sales-global-prod"].capacity_id == lower(var.workspace_capacity_ids["sales-global-prod"]) &&
      output.workspace_inventory["finance-global-prod"].capacity_id == var.workspace_capacity_ids["finance-global-prod"] &&
      output.workspace_inventory["finance-global-dev"].capacity_id == var.capacity_id &&
      output.shared_capacity_id == null &&
      length(data.fabric_capacity.target) == 4 &&
      length(output.workspace_inventory) == 16
    )
    error_message = "Workspace overrides must win over domain overrides, which must win over the fallback. Preflight each distinct target once."
  }
}

run "reject_unknown_capacity_override_keys" {
  command = plan

  variables {
    domain_capacity_ids    = { unknown = "22222222-2222-2222-2222-222222222222" }
    workspace_capacity_ids = { sales-project01-prod = "22222222-2222-2222-2222-222222222222" }
  }
  expect_failures = [var.domain_capacity_ids, var.workspace_capacity_ids]
}

run "reject_invalid_capacity_override_ids" {
  command = plan

  variables {
    domain_capacity_ids    = { sales = "/subscriptions/not-a-fabric-guid" }
    workspace_capacity_ids = { sales-global-dev = null }
  }
  expect_failures = [var.domain_capacity_ids, var.workspace_capacity_ids]
}

run "reject_inactive_target_capacity" {
  command = plan

  override_data {
    target = data.fabric_capacity.target["22222222-2222-2222-2222-222222222222"]
    values = { state = "Inactive" }
  }

  variables {
    domain_capacity_ids = { sales = "22222222-2222-2222-2222-222222222222" }
  }
  expect_failures = [data.fabric_capacity.target]
}

run "projects_and_production" {
  command = plan

  variables {
    organization_prefix = "fabrikam"
    domains = {
      sales = {
        display_name = "Sales"
        projects = {
          forecasting = { production_enabled = true }
          analytics   = {}
        }
      }
    }
  }

  assert {
    condition     = length(module.workspace) == 9 && length(fabric_domain.this) == 2
    error_message = "Custom business-domain map replaces defaults; IT remains four workspaces."
  }

  assert {
    condition     = module.workspace["sales-forecasting-prod"].display_name == "fabrikam-sales-forecasting-prod" && contains(keys(module.workspace), "sales-analytics-dev") && !contains(keys(module.workspace), "sales-analytics-prod")
    error_message = "Project production must be opt-in independently for each project."
  }
}

run "reuse_groups_for_one_workspace" {
  command = plan

  variables {
    workspace_group_ids = {
      sales-global-dev = {
        admin       = "22222222-2222-2222-2222-222222222222"
        member      = "33333333-3333-3333-3333-333333333333"
        contributor = "44444444-4444-4444-4444-444444444444"
        viewer      = "55555555-5555-5555-5555-555555555555"
      }
    }
  }

  assert {
    condition     = alltrue([for role, id in module.workspace["sales-global-dev"].group_ids : id == var.workspace_group_ids["sales-global-dev"][role]]) && length(module.workspace) == 16
    error_message = "Existing group IDs must pass through unchanged without changing the topology."
  }
}

run "reject_capacity_resource_id" {
  command = plan
  variables {
    capacity_id = "/subscriptions/not-a-fabric-guid"
  }
  expect_failures = [var.capacity_id]
}

run "reject_unknown_workspace_override" {
  command = plan
  variables {
    workspace_group_ids = {
      sales-typo-dev = {
        admin       = "22222222-2222-2222-2222-222222222222"
        member      = "33333333-3333-3333-3333-333333333333"
        contributor = "44444444-4444-4444-4444-444444444444"
        viewer      = "55555555-5555-5555-5555-555555555555"
      }
    }
  }
  expect_failures = [var.workspace_group_ids]
}

run "reject_partial_group_override" {
  command = plan
  variables {
    workspace_group_ids = {
      sales-global-dev = {
        admin = "22222222-2222-2222-2222-222222222222"
      }
    }
  }
  expect_failures = [var.workspace_group_ids]
}

run "reject_duplicate_role_groups" {
  command = plan
  variables {
    workspace_group_ids = {
      sales-global-dev = {
        admin       = "22222222-2222-2222-2222-222222222222"
        member      = "22222222-2222-2222-2222-222222222222"
        contributor = "22222222-2222-2222-2222-222222222222"
        viewer      = "22222222-2222-2222-2222-222222222222"
      }
    }
  }
  expect_failures = [var.workspace_group_ids]
}

run "reject_reserved_it_domain" {
  command = plan
  variables {
    domains = {
      it = { display_name = "IT", projects = { project01 = {} } }
    }
  }
  expect_failures = [var.domains]
}

run "reject_domain_without_project" {
  command = plan
  variables {
    domains = {
      sales = { display_name = "Sales", projects = {} }
    }
  }
  expect_failures = [var.domains]
}

run "reject_rendered_domain_name_over_40_characters" {
  command = plan
  variables {
    domains = {
      sales = { display_name = "123456789012345678901234567890123", projects = { project01 = {} } }
    }
  }
  expect_failures = [var.domains]
}

run "reject_rendered_domain_name_with_long_prefix" {
  command = plan
  variables {
    organization_prefix = "abcdefghijklmnopqrstuvwx"
    domains = {
      sales = { display_name = "1234567890123456", projects = { project01 = {} } }
    }
  }
  expect_failures = [var.domains]
}

run "accept_trimmed_domain_name_at_40_characters" {
  command = plan
  variables {
    organization_prefix = "abcdefghijklmnopqrstuvwx"
    domains = {
      sales = { display_name = " 123456789012345 ", projects = { project01 = {} } }
    }
  }

  assert {
    condition     = fabric_domain.this["sales"].display_name == "abcdefghijklmnopqrstuvwx-123456789012345" && fabric_domain.this["it"].display_name == "abcdefghijklmnopqrstuvwx-IT"
    error_message = "A trimmed 40-character rendered domain name and the prefixed IT domain must remain valid."
  }
}

run "reject_reserved_project_slug" {
  command = plan
  variables {
    domains = {
      sales = { display_name = "Sales", projects = { global = {} } }
    }
  }
  expect_failures = [var.domains]
}

run "reject_ambiguous_names" {
  command = plan
  variables {
    domains = {
      sales   = { display_name = "Sales", projects = { project01 = {} } }
      finance = { display_name = " sales ", projects = { project01 = {} } }
    }
  }
  expect_failures = [var.domains]
}

run "reject_null_project" {
  command = plan
  variables {
    domains = {
      sales = { display_name = "Sales", projects = { project01 = null } }
    }
  }
  expect_failures = [var.domains]
}

run "reject_null_role_group" {
  command = plan
  variables {
    workspace_group_ids = {
      sales-global-dev = {
        admin       = null
        member      = "33333333-3333-3333-3333-333333333333"
        contributor = "44444444-4444-4444-4444-444444444444"
        viewer      = "55555555-5555-5555-5555-555555555555"
      }
    }
  }
  expect_failures = [var.workspace_group_ids]
}
