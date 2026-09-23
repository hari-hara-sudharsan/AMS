output "dashboard_url" {
  description = "Dashboard URL via its Cloud Run service (INTERNAL_LOAD_BALANCING ingress — only reachable through dashboard_armor_url below or from within the VPC, not directly)."
  value       = module.containers.dashboard_fqdn
}

output "dashboard_armor_url" {
  description = "Public dashboard URL via the Cloud Armor-fronted serverless NEG + global LB (modules/containers/cloud_armor.tf). This is the actual externally-reachable dashboard URL now that dashboard's Cloud Run ingress is INTERNAL_LOAD_BALANCING."
  value       = module.containers.dashboard_armor_url
}

output "gateway_url" {
  description = "LiteLLM gateway URL (Cloud Run)."
  value       = module.containers.gateway_fqdn
}

output "model_hub_url" {
  description = "Model hub URL (Cloud Run)."
  value       = module.containers.model_hub_fqdn
}

output "economics_internal_url" {
  description = "Economics service URL (Cloud Run, internal-only)."
  value       = module.containers.economics_internal_url
}

output "action_item_engine_internal_url" {
  description = "Action-item-engine service URL (Cloud Run, internal-only)."
  value       = module.containers.action_item_engine_internal_url
}

output "control_plane_internal_url" {
  description = "Control-plane service URL (Cloud Run, internal-only)."
  value       = module.containers.control_plane_internal_url
}

output "secret_ids" {
  description = "Secret Manager secret IDs seeded via var.app_secrets."
  value       = module.secrets.secret_ids
}

output "cicd_github_connection_installation_uri" {
  description = "Console URL to complete the one-time GitHub App install/authorize handshake for Cloud Build (see modules/cicd's header comment and ./README.md's known gaps). Null until GCP assigns it."
  value       = module.cicd.github_connection_installation_uri
}

output "cicd_trigger_ids" {
  description = "Map of service key => Cloud Build trigger ID, one per buildable service (economics, action_item_engine, control_plane, model_hub, dashboard, gateway)."
  value       = module.cicd.trigger_ids
}
