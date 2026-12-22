mock_provider "fabric" {
  mock_data "fabric_capacity" {
    defaults = {
      state = "Active"
    }
  }
}
mock_provider "azuread" {}

# Isolate root domain wiring from child resources; the child has its own tests.
override_module {
  target = module.workspace["it-governance-dev"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000001"
    display_name        = "contoso-it-governance-dev"
    group_ids           = {}
    role_assignment_ids = {}
  }
}
override_module {
  target = module.workspace["it-governance-prod"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000002"
    display_name        = "contoso-it-governance-prod"
    group_ids           = {}
    role_assignment_ids = {}
  }
}
override_module {
  target = module.workspace["it-ingestion-dev"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000003"
    display_name        = "contoso-it-ingestion-dev"
    group_ids           = {}
    role_assignment_ids = {}
  }
}
override_module {
  target = module.workspace["it-ingestion-prod"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000004"
    display_name        = "contoso-it-ingestion-prod"
    group_ids           = {}
    role_assignment_ids = {}
  }
}
override_module {
  target = module.workspace["sales-global-dev"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000005"
    display_name        = "contoso-sales-global-dev"
    group_ids           = {}
    role_assignment_ids = {}
  }
}
override_module {
  target = module.workspace["sales-global-prod"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000006"
    display_name        = "contoso-sales-global-prod"
    group_ids           = {}
    role_assignment_ids = {}
  }
}
override_module {
  target = module.workspace["sales-project01-dev"]
  outputs = {
    id                  = "10000000-0000-0000-0000-000000000007"
    display_name        = "contoso-sales-project01-dev"
    group_ids           = {}
    role_assignment_ids = {}
  }
}

run "domain_membership_and_inventory" {
  command = plan

  variables {
    capacity_id = "11111111-1111-1111-1111-111111111111"
    domains = {
      sales = { display_name = "Sales", projects = { project01 = {} } }
    }
  }

  assert {
    condition     = alltrue([for key, assignment in fabric_domain_workspace_assignments.this : length(assignment.workspace_ids) == (key == "it" ? 4 : 3)])
    error_message = "Domain membership must include every workspace exactly once."
  }

  assert {
    condition = alltrue([
      for key, workspace in output.workspace_inventory :
      workspace.id == module.workspace[key].id &&
      contains(fabric_domain_workspace_assignments.this[local.workspaces[key].domain].workspace_ids, workspace.id)
    ])
    error_message = "The exported inventory and actual domain memberships must agree."
  }
}
