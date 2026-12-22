mock_provider "azurerm" {}

variables {
  capacity_provisioning = {
    subscription_id     = "11111111-1111-4111-8111-111111111111"
    resource_group_name = "rg-fabric-sandbox"
    tenant_id           = "22222222-2222-4222-8222-222222222222"
  }
}

run "create_only_declared_capacities" {
  command = plan

  variables {
    creates = {
      sales = {
        name   = "contososalessandbox"
        region = "westeurope"
        sku    = "F8"
        admins = ["admin@contoso.example"]
      }
    }
  }

  assert {
    condition = (
      toset(keys(azurerm_fabric_capacity.this)) == toset(["sales"]) &&
      azurerm_fabric_capacity.this["sales"].resource_group_name == "rg-fabric-sandbox" &&
      azurerm_fabric_capacity.this["sales"].sku[0].name == "F8"
    )
    error_message = "The capacity stack must manage only the explicitly declared Azure capacities."
  }
}

run "reject_unpaid_sku" {
  command = plan

  variables {
    creates = {
      sales = {
        name   = "contososalessandbox"
        region = "westeurope"
        sku    = "F0"
        admins = ["admin@contoso.example"]
      }
    }
  }

  expect_failures = [var.creates]
}
