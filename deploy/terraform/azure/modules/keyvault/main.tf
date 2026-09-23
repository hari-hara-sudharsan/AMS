###############################################################################
# Key Vault — RBAC auth, private endpoint + private DNS. Mirrors kv-aep-eastus.
# Secrets are seeded from the (sensitive) `secrets` map; empty values skipped.
###############################################################################

resource "azurerm_key_vault" "kv" {
  name                          = "kv-${var.name_prefix}-${var.location}"
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  public_network_access_enabled = var.public_network_access_enabled
  purge_protection_enabled      = false
  tags                          = var.tags

  network_acls {
    bypass         = "AzureServices"
    default_action = var.network_default_action
  }
}

# Let the deployer write secrets (RBAC). Needs roleAssignments/write on the caller.
resource "azurerm_role_assignment" "deployer_secrets_officer" {
  scope                = azurerm_key_vault.kv.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = var.admin_object_id
}

# Seed secrets. Empty values are filtered out so partial seeding is safe.
# for_each iterates the (non-sensitive) secret NAMES; values stay sensitive.
resource "azurerm_key_vault_secret" "seed" {
  for_each     = nonsensitive(toset([for k, v in var.secrets : k if trimspace(v) != ""]))
  name         = each.key
  value        = var.secrets[each.key]
  key_vault_id = azurerm_key_vault.kv.id
  depends_on   = [azurerm_role_assignment.deployer_secrets_officer]
}

# ── Private endpoint + private DNS ──────────────────────────────────────────
resource "azurerm_private_dns_zone" "kv" {
  name                = "privatelink.vaultcore.azure.net"
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_private_dns_zone_virtual_network_link" "kv" {
  name                  = "link-kv-${var.name_prefix}"
  resource_group_name   = var.resource_group_name
  private_dns_zone_name = azurerm_private_dns_zone.kv.name
  virtual_network_id    = var.vnet_id
  registration_enabled  = false
  tags                  = var.tags
}

resource "azurerm_private_endpoint" "kv" {
  name                = "pe-kv-${var.name_prefix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  subnet_id           = var.pe_subnet_id
  tags                = var.tags

  private_service_connection {
    name                           = "kv"
    private_connection_resource_id = azurerm_key_vault.kv.id
    subresource_names              = ["vault"]
    is_manual_connection           = false
  }

  private_dns_zone_group {
    name                 = "default"
    private_dns_zone_ids = [azurerm_private_dns_zone.kv.id]
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "vault_id" {
  value = azurerm_key_vault.kv.id
}

output "vault_name" {
  value = azurerm_key_vault.kv.name
}

output "vault_uri" {
  value = azurerm_key_vault.kv.vault_uri
}
