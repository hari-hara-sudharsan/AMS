###############################################################################
# Vault (KMS) — mirrors ../../azure/modules/keyvault's seed pattern. A Vault
# secret requires an encryption key, so this module provisions both.
###############################################################################

resource "oci_kms_vault" "main" {
  compartment_id = var.compartment_ocid
  display_name   = "vault-${var.name_prefix}"
  vault_type     = "DEFAULT"
  freeform_tags  = var.tags
}

resource "oci_kms_key" "secrets" {
  compartment_id      = var.compartment_ocid
  display_name        = "key-${var.name_prefix}-secrets"
  management_endpoint  = oci_kms_vault.main.management_endpoint
  freeform_tags        = var.tags

  key_shape {
    algorithm = "AES"
    length    = 32
  }
}

resource "oci_vault_secret" "seed" {
  for_each       = nonsensitive(toset([for k, v in var.secrets : k if trimspace(v) != ""]))
  compartment_id = var.compartment_ocid
  vault_id       = oci_kms_vault.main.id
  key_id         = oci_kms_key.secrets.id
  secret_name    = "${var.name_prefix}-${each.key}"
  freeform_tags  = var.tags

  secret_content {
    content_type = "BASE64"
    content      = base64encode(var.secrets[each.key])
  }
}

output "secret_ids" {
  description = "Map of secret name => OCID, for IAM policy scoping."
  value       = { for k, s in oci_vault_secret.seed : k => s.id }
}

output "vault_id" {
  value = oci_kms_vault.main.id
}
