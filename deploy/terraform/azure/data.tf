# External resources that already exist and are NOT managed by this stack.
# We only READ them (FQDNs, IDs) to wire the app together.

data "azurerm_client_config" "current" {}

# Shared container registry (RG rdm-2436) that holds the app images.
data "azurerm_container_registry" "acr" {
  name                = var.acr_name
  resource_group_name = var.acr_resource_group
}

# Managed Postgres flexible server (control state). Referenced for its FQDN.
data "azurerm_postgresql_flexible_server" "pg" {
  name                = var.postgres_server_name
  resource_group_name = var.postgres_resource_group
}
