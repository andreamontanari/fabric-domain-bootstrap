terraform {
  required_version = ">= 1.9.0, < 2.0.0"

  required_providers {
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.14.0"
    }
    external = {
      source  = "hashicorp/external"
      version = "~> 2.3.0"
    }
    fabric = {
      source  = "microsoft/fabric"
      version = "~> 1.16.0"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.10.0"
    }
  }
}
