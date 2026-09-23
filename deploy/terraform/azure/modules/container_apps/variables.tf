variable "name_prefix" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "log_analytics_workspace_id" { type = string }
variable "aca_subnet_id" { type = string }
variable "acr_login_server" { type = string }
variable "acr_id" { type = string }

variable "gateway_image" { type = string }
variable "model_hub_image" { type = string }
variable "dashboard_image" { type = string }
variable "opa_image" { type = string }
variable "economics_image" { type = string }
variable "action_item_engine_image" { type = string }
variable "control_plane_image" { type = string }

variable "scale" {
  type = map(object({
    min = number
    max = number
  }))
}

variable "gateway_target_port" {
  type    = number
  default = 4000
}
variable "model_hub_target_port" {
  type    = number
  default = 8080
}
variable "dashboard_target_port" {
  type    = number
  default = 3000
}
variable "opa_target_port" {
  type    = number
  default = 8181
}
variable "economics_target_port" {
  type    = number
  default = 8001
}
variable "action_item_engine_target_port" {
  type    = number
  default = 8002
}
variable "control_plane_target_port" {
  type    = number
  default = 8003
}

# Runtime config injected into the apps (structure replicated; values supplied
# by the operator — the same secrets Deploy-AepGateway.ps1 injects).
variable "gateway_env" {
  type    = map(string)
  default = {}
}
variable "gateway_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "model_hub_env" {
  type    = map(string)
  default = {}
}
# Model hub (compressor) needs LITELLM_MASTER_KEY as a secret, not a plain env var.
variable "model_hub_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}
# Login secrets for the dashboard (e.g. neuro-database-url, auth-session-secret).
variable "dashboard_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}

# economics (:8001) — internal only, reached by action_item_engine + dashboard.
variable "economics_env" {
  type    = map(string)
  default = {}
}
variable "economics_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}

# action_item_engine (:8002) — internal only. No health endpoint exists; relies
# on Container Apps' default TCP startup check, not an HTTP probe.
variable "action_item_engine_env" {
  type    = map(string)
  default = {}
}
variable "action_item_engine_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}

# control_plane (:8003) — internal only. Runs `alembic upgrade head` at
# container startup (baked into its Dockerfile CMD) when RUN_MIGRATIONS_ON_STARTUP
# is set via control_plane_env.
variable "control_plane_env" {
  type    = map(string)
  default = {}
}
variable "control_plane_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}

variable "tags" { type = map(string) }
