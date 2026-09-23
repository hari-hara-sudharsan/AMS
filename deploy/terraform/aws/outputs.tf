output "vpc_id" {
  value = module.network.vpc_id
}

output "dashboard_url" {
  description = "Dashboard URL via its ECS Fargate ALB (the sole public entrypoint; also WAF-protected — see modules/containers' aws_wafv2_web_acl.dashboard)."
  value       = module.containers.dashboard_fqdn
}

output "gateway_url" {
  description = "LiteLLM gateway URL (ECS Fargate ALB)."
  value       = module.containers.gateway_fqdn
}

output "model_hub_url" {
  description = "Model hub URL (ECS Fargate ALB)."
  value       = module.containers.model_hub_fqdn
}

output "economics_internal_url" {
  description = "Economics internal Cloud Map URL (no ALB — internal-only, reachable from other tasks in the containers subnet)."
  value       = module.containers.economics_internal_url
}

output "action_item_engine_internal_url" {
  description = "Action-item-engine internal Cloud Map URL (no ALB — internal-only; no HTTP health check either, see modules/containers' header comment)."
  value       = module.containers.action_item_engine_internal_url
}

output "control_plane_internal_url" {
  description = "Control-plane internal Cloud Map URL (no ALB — internal-only)."
  value       = module.containers.control_plane_internal_url
}

output "secret_arns" {
  description = "Secrets Manager ARNs seeded from app_secrets (general-purpose, out-of-band)."
  value       = module.secrets.secret_arns
}

output "codestar_connection_arn" {
  description = "Shared CodeStar Connection ARN the cicd module's 6 CodeBuild projects use as their GitHub source. REQUIRES a one-time manual authorization click in the AWS Console (Developer Tools -> Settings -> Connections) before any build can run — Terraform cannot complete this handshake. See ./README.md's known-gaps section."
  value       = var.enable_cicd ? module.cicd[0].codestar_connection_arn : "cicd disabled"
}

output "cicd_project_names" {
  description = "The 6 CodeBuild project names (economics, action_item_engine, control_plane, model_hub, dashboard, gateway)."
  value       = var.enable_cicd ? module.cicd[0].project_names : {}
}
