###############################################################################
# Secrets Manager — mirrors ../../azure/modules/keyvault's seed pattern.
# Uses the account's default aws/secretsmanager KMS key (no custom CMK, to
# keep this a straight port — revisit if a dedicated CMK is required for
# compliance).
###############################################################################

resource "aws_secretsmanager_secret" "seed" {
  for_each = nonsensitive(toset([for k, v in var.secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/${each.key}"
  tags     = var.tags
}

resource "aws_secretsmanager_secret_version" "seed" {
  for_each      = nonsensitive(toset([for k, v in var.secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.seed[each.key].id
  secret_string = var.secrets[each.key]
}

output "secret_arns" {
  description = "Map of secret name => ARN, for IAM policy scoping."
  value       = { for k, s in aws_secretsmanager_secret.seed : k => s.arn }
}
