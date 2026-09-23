###############################################################################
# Secret Manager — mirrors ../../azure/modules/keyvault's seed pattern.
###############################################################################

resource "google_secret_manager_secret" "seed" {
  for_each  = nonsensitive(toset([for k, v in var.secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-${each.key}"
  labels    = var.tags

  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "seed" {
  for_each    = nonsensitive(toset([for k, v in var.secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.seed[each.key].id
  secret_data = var.secrets[each.key]
}

output "secret_ids" {
  description = "Map of secret name => full secret resource ID, for IAM binding scoping."
  value       = { for k, s in google_secret_manager_secret.seed : k => s.id }
}
