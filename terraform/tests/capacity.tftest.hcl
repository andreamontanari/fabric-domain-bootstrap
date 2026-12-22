mock_provider "azuread" {
  mock_data "azuread_client_config" {
    defaults = {
      object_id = "44444444-4444-4444-8444-444444444444"
    }
  }
}
mock_provider "external" {}
mock_provider "fabric" {
  mock_data "fabric_capacity" {
    defaults = {
      state = "Active"
    }
  }
}

run "reject_unknown_workspace_before_purchase" {
  command = plan

  variables {
    capacities = { shared = { existing_id = "22222222-2222-4222-8222-222222222222" } }
    capacity_placement = {
      default    = "shared"
      workspaces = { sales-project01-prod = "shared" }
    }
  }

  expect_failures = [var.capacity_placement]
}

run "all_existing" {
  command = plan

  variables {
    capacities         = { shared = { existing_id = "22222222-2222-4222-8222-222222222222" } }
    capacity_placement = { default = "shared" }
  }

  assert {
    condition     = length(azapi_resource.capacity) == 0 && length(data.external.fabric_capacity) == 0 && output.shared_capacity_id == var.capacities.shared.existing_id
    error_message = "Existing aliases must not create Azure resources or call the resolver."
  }
}

run "all_new_plan_without_guid" {
  command = plan

  variables {
    capacity_provisioning = {
      subscription_id     = "11111111-1111-4111-8111-111111111111"
      resource_group_name = "rg-fabric-sandbox"
      tenant_id           = "22222222-2222-4222-8222-222222222222"
    }
    capacities = {
      shared = { create = {
        name   = "contososandbox"
        region = "westeurope"
        sku    = "F8"
        admins = ["admin@contoso.example"]
      } }
    }
    capacity_placement = { default = "shared" }
  }

  assert {
    condition     = length(azapi_resource.capacity) == 1 && length(data.external.fabric_capacity) == 1 && length(data.fabric_capacity.target) == 0 && length(module.workspace) == 16
    error_message = "The plan must know all resource keys before the new Fabric GUID is discovered."
  }
}

run "mixed_placement_keeps_known_targets" {
  command = plan

  variables {
    capacity_provisioning = {
      subscription_id     = "11111111-1111-4111-8111-111111111111"
      resource_group_name = "rg-fabric-sandbox"
      tenant_id           = "22222222-2222-4222-8222-222222222222"
    }
    capacities = {
      shared = { existing_id = "22222222-2222-4222-8222-222222222222" }
      sales = { create = {
        name   = "contososales"
        region = "westeurope"
        sku    = "F8"
        admins = ["admin@contoso.example"]
      } }
    }
    capacity_placement = {
      default    = "shared"
      domains    = { sales = "sales" }
      workspaces = { sales-global-prod = "shared" }
    }
    group_owner_object_ids = ["44444444-4444-4444-8444-444444444444"]
  }

  assert {
    condition = (
      output.workspace_inventory["sales-global-prod"].capacity_id == var.capacities.shared.existing_id &&
      output.workspace_inventory["it-governance-dev"].capacity_id == var.capacities.shared.existing_id &&
      one(keys(output.capacity_arm_ids)) == "sales" && one(keys(data.external.fabric_capacity)) == "sales" &&
      local.workspace_capacity_aliases["sales-global-dev"] == "sales"
    )
    error_message = "Mixed placement must preserve the workspace override and shared GUID while resolving the new domain capacity during apply."
  }
}
