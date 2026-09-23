variable "name_prefix" { type = string }
variable "project_id" { type = string }
variable "region" { type = string }
variable "network_id" { type = string }
variable "containers_subnet_name" { type = string }

variable "artifact_registry_url" { type = string }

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
variable "model_hub_secrets" {
  description = "Secret env vars for the model-hub (compressor) service, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY."
  type        = map(string)
  sensitive   = true
  default     = {}
}
variable "dashboard_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}

# ── economics (:8001) ───────────────────────────────────────────────────────
variable "economics_env" {
  description = "Plain env vars for economics, e.g. LANGFUSE_HOST."
  type        = map(string)
  default     = {}
}
variable "economics_secrets" {
  description = "Secret env vars for economics: database-url (required), database-pooler-url (optional), langfuse-public-key (required), langfuse-secret-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

# ── action-item-engine (:8002) — no HTTP health endpoint; relies on Cloud
# Run's default TCP startup probe. Must never scale past 1 instance — it runs
# an in-process APScheduler and a second instance would double-run rules.
# ───────────────────────────────────────────────────────────────────────────
variable "action_item_engine_env" {
  description = "Plain env vars for action-item-engine, beyond the computed ECONOMICS_SERVICE_URL/LITELLM_URL."
  type        = map(string)
  default     = {}
}
variable "action_item_engine_secrets" {
  description = "Secret env vars for action-item-engine: litellm-master-key (required), langfuse-public-key (required), langfuse-secret-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

# ── control-plane (:8003) ───────────────────────────────────────────────────
variable "control_plane_env" {
  description = "Plain env vars for control-plane keyed by literal env var name (e.g. { RUN_MIGRATIONS_ON_STARTUP = \"true\" }), beyond the computed LITELLM_URL."
  type        = map(string)
  default     = {}
}
variable "control_plane_secrets" {
  description = "Secret env vars for control-plane: database-url (required, also used by its Alembic startup migration), litellm-master-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "tags" { type = map(string) }
