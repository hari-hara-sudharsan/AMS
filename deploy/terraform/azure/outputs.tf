output "resource_group" {
  description = "The resource group all AEP resources live in."
  value       = azurerm_resource_group.aep.name
}

output "frontend_url_appgw" {
  description = "Public dashboard URL via the Application Gateway WAF (if enabled). Backend is the dashboard Container App's FQDN, not a VM."
  value       = var.enable_app_gateway ? module.appgw[0].frontend_url : "app-gateway disabled"
}

output "dashboard_url_aca" {
  description = "Dashboard URL via Container Apps ingress (direct, no WAF layer)."
  value       = module.container_apps.dashboard_fqdn
}

output "gateway_url" {
  description = "LiteLLM gateway HTTPS URL (Container Apps)."
  value       = module.container_apps.gateway_fqdn
}

output "model_hub_url" {
  description = "Model hub / compressor HTTPS URL (Container Apps)."
  value       = module.container_apps.model_hub_fqdn
}

output "economics_internal_url" {
  description = "Economics service internal-only FQDN (Container Apps). Not publicly reachable; shares the \"aca\" Container Apps environment with dashboard so this FQDN resolves for it."
  value       = module.container_apps.economics_internal_fqdn
}

output "action_item_engine_internal_url" {
  description = "Action-item-engine service internal-only FQDN (Container Apps). Not publicly reachable."
  value       = module.container_apps.action_item_engine_internal_fqdn
}

output "control_plane_internal_url" {
  description = "Control-plane service internal-only FQDN (Container Apps). Not publicly reachable."
  value       = module.container_apps.control_plane_internal_fqdn
}

output "key_vault_uri" {
  description = "Key Vault URI. Since the no-VM redesign, no VM reads this at deploy time — it exists purely as a secrets store an operator or external process can seed/read (see kv_secrets); Container Apps get their own config via the *_secrets variables instead, wired directly as Terraform-managed container secrets."
  value       = module.keyvault.vault_uri
}

output "postgres_fqdn" {
  description = "External Postgres FQDN referenced by the services."
  value       = data.azurerm_postgresql_flexible_server.pg.fqdn
}

output "cicd_task_ids" {
  description = "ACR Task IDs, one per buildable service (economics, action_item_engine, control_plane, model_hub, dashboard, gateway). opa is excluded — no Dockerfile in this repo."
  value       = module.cicd.task_ids
}
