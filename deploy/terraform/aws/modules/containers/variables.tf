variable "name_prefix" { type = string }
variable "vpc_id" { type = string }
variable "containers_subnet_id" { type = string }
variable "containers_security_group_id" { type = string }
variable "public_subnet_ids" { type = list(string) }
variable "alb_security_group_id" { type = string }

variable "ecr_repository_url" { type = string }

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
  description = "Secret env vars for the model-hub (compressor) task, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY, stored in Secrets Manager."
  type        = map(string)
  sensitive   = true
  default     = {}
}
variable "dashboard_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}

# economics — internal-only (no ALB), reached via Cloud Map.
variable "economics_env" {
  description = "Plain (non-secret) environment variables for the economics task (e.g. LANGFUSE_HOST)."
  type        = map(string)
  default     = {}
}
variable "economics_secrets" {
  description = "Secret env vars for the economics task. Expected keys: database-url (required), database-pooler-url (optional), langfuse-public-key (required), langfuse-secret-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

# action_item_engine — internal-only (no ALB, no HTTP health check: the
# service exposes no /health route). ECONOMICS_SERVICE_URL is wired
# automatically to economics' Cloud Map address (see main.tf's
# action_item_engine_plain_env local) — do not pass it here, it will be
# overridden.
variable "action_item_engine_env" {
  description = "Plain (non-secret) environment variables for the action-item-engine task (e.g. LITELLM_URL)."
  type        = map(string)
  default     = {}
}
variable "action_item_engine_secrets" {
  description = "Secret env vars for the action-item-engine task. Expected keys: database-url, litellm-master-key, langfuse-public-key, langfuse-secret-key (all required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

# control_plane — internal-only (no ALB).
variable "control_plane_env" {
  description = "Plain (non-secret) environment variables for the control-plane task (e.g. LITELLM_URL, RUN_MIGRATIONS_ON_STARTUP)."
  type        = map(string)
  default     = {}
}
variable "control_plane_secrets" {
  description = "Secret env vars for the control-plane task. Expected keys: database-url (also consumed by the Dockerfile CMD's `alembic upgrade head` at startup), litellm-master-key (both required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "tags" { type = map(string) }
