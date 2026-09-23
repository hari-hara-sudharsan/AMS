output "dashboard_url" {
  description = "Dashboard URL via the containers Load Balancer."
  value       = module.containers.dashboard_fqdn
}

output "gateway_url" {
  description = "LiteLLM gateway URL (containers Load Balancer, port 8080)."
  value       = module.containers.gateway_fqdn
}

output "model_hub_url" {
  description = "Model hub (compressor) URL (containers Load Balancer, port 8081)."
  value       = module.containers.model_hub_fqdn
}

output "opa_internal_url" {
  description = "OPA internal-only URL (private VNIC IP, no LB)."
  value       = module.containers.opa_internal_url
}

output "economics_internal_url" {
  description = "Economics service internal-only URL (private VNIC IP, no LB)."
  value       = module.containers.economics_internal_url
}

output "action_item_engine_internal_url" {
  description = "Action Item Engine internal-only URL (private VNIC IP, no LB)."
  value       = module.containers.action_item_engine_internal_url
}

output "control_plane_internal_url" {
  description = "Control Plane internal-only URL (private VNIC IP, no LB)."
  value       = module.containers.control_plane_internal_url
}

output "secret_ids" {
  description = "Vault secret OCIDs seeded from var.app_secrets."
  value       = module.secrets.secret_ids
}

output "cicd_build_pipeline_ids" {
  description = "Map of service name => OCI DevOps Build Pipeline OCID."
  value       = module.cicd.build_pipeline_ids
}

output "cicd_connection_id" {
  description = "OCI DevOps GitHub connection OCID (GITHUB_ACCESS_TOKEN type, PAT-based, no manual browser authorization step required)."
  value       = module.cicd.connection_id
}
