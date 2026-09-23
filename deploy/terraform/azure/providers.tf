provider "azurerm" {
  subscription_id = var.subscription_id

  features {
    key_vault {
      # Keep secrets recoverable — don't hard-purge on destroy in shared subs.
      purge_soft_delete_on_destroy    = false
      recover_soft_deleted_key_vaults = true
    }
    resource_group {
      # Fail loudly if a destroy would orphan resources we didn't track.
      prevent_deletion_if_contains_resources = true
    }
  }
}

provider "random" {}
