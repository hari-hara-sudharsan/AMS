###############################################################################
# Core / account
###############################################################################

variable "region" {
  description = "Target AWS region for all resources."
  type        = string
  default     = "us-east-1"
}

variable "name_prefix" {
  description = "Short prefix for resource names. Change per environment to avoid global-name collisions (e.g. aepdev)."
  type        = string
  default     = "aep"
}

variable "environment" {
  description = "Environment label (prod|dev|staging). Applied as a tag and usable in names."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["prod", "dev", "staging"], var.environment)
    error_message = "environment must be one of: prod, dev, staging."
  }
}

variable "tags" {
  description = "Tags applied to every resource."
  type        = map(string)
  default = {
    project = "agent-economics-platform"
    managed = "terraform"
  }
}

###############################################################################
# Network
###############################################################################

variable "vpc_cidr" {
  description = "VPC CIDR."
  type        = string
  default     = "10.30.0.0/16"
}

variable "subnet_cidrs" {
  description = "Per-subnet CIDRs for the single-AZ private tier. Must contain exactly the keys app/containers/func/data — main.tf's modules index this map directly by those names. The 'app' subnet is a leftover reservation from the deleted backend VM (no current consumer) and 'func' from the deleted deploy-bridge Lambda — both kept as reserved blocks rather than reshuffling the CIDR layout for a Terraform-only pass. Public (ALB) subnets are separate — see public_subnet_cidrs, which need 2 AZs minimum for the ALB."
  type        = map(string)
  default = {
    app        = "10.30.2.0/24" # reserved, no current consumer (former backend VM subnet)
    containers = "10.30.8.0/23" # ECS Fargate tasks (needs a larger block)
    func       = "10.30.4.0/24" # reserved, no current consumer (former deploy-bridge Lambda VPC config)
    data       = "10.30.3.0/24" # reserved for a future RDS/managed DB, unused today
  }

  validation {
    condition     = length(setsubtract(["app", "containers", "func", "data"], keys(var.subnet_cidrs))) == 0
    error_message = "subnet_cidrs must define all four keys: app, containers, func, data."
  }
}

variable "availability_zones" {
  description = "AZs for the app/containers/func/data tier (index 0 only — single-AZ, matching the Azure port's original topology)."
  type        = list(string)
  default     = ["us-east-1a"]
}

variable "public_subnet_cidrs" {
  description = "Public (ALB) subnet CIDRs — one per AZ. An AWS ALB requires subnets in at least 2 AZs even though the rest of this stack is single-AZ."
  type        = map(string)
  default = {
    "us-east-1a" = "10.30.1.0/24"
    "us-east-1b" = "10.30.5.0/24"
  }

  validation {
    condition     = length(var.public_subnet_cidrs) >= 2
    error_message = "public_subnet_cidrs must define at least 2 AZs (ALB requirement)."
  }
}

###############################################################################
# External resources (NOT created here — referenced by data sources)
###############################################################################

variable "ecr_repository_url" {
  description = "Existing ECR registry host (account.dkr.ecr.region.amazonaws.com) that holds the app images."
  type        = string
}

variable "postgres_endpoint" {
  description = "Existing Postgres endpoint (RDS/Aurora), referenced for its address only. Leave empty if not yet provisioned."
  type        = string
  default     = ""
}

###############################################################################
# Containers — images & sizing. ALL SEVEN services are ECS Fargate images
# now (no backend VM) — economics/action_item_engine/control_plane joined
# gateway/model_hub/dashboard/opa as container images this pass.
###############################################################################

variable "gateway_image" {
  description = "AEP LiteLLM gateway image (ECR-relative repo:tag)."
  type        = string
  default     = "aep/gateway:v10"
}

variable "model_hub_image" {
  description = "Model hub image (LLMLingua-2 + DeBERTa) — services/compressor's Dockerfile."
  type        = string
  default     = "aep/model-hub:v2"
}

variable "dashboard_image" {
  description = "Dashboard image tag."
  type        = string
  default     = "aep-dashboard:latest"
}

variable "opa_image" {
  description = "OPA policy engine image (public, not in ECR)."
  type        = string
  default     = "openpolicyagent/opa:1.17.1"
}

variable "economics_image" {
  description = "Economics service image (ECR-relative repo:tag) — services/economics's Dockerfile."
  type        = string
  default     = "aep/economics:latest"
}

variable "action_item_engine_image" {
  description = "Action-item-engine service image (ECR-relative repo:tag) — services/action-item-engine's Dockerfile."
  type        = string
  default     = "aep/action-item-engine:latest"
}

variable "control_plane_image" {
  description = "Control-plane service image (ECR-relative repo:tag) — services/control-plane's Dockerfile."
  type        = string
  default     = "aep/control-plane:latest"
}

variable "containers_scale" {
  description = "min/max task-count bounds per app. Must contain exactly the keys gateway/dashboard/model_hub/opa/economics/action_item_engine/control_plane — modules/containers indexes this map directly by those names. action_item_engine and control_plane are pinned to min=max=1: action_item_engine's AsyncIOScheduler is process-local (Dockerfile CMD --workers 1 — N task instances would fire every rule N times per cycle) and control_plane's Dockerfile CMD runs `alembic upgrade head` on every container start (concurrent instances migrating simultaneously would race). Do not raise either past max=1."
  type = map(object({
    min = number
    max = number
  }))
  default = {
    gateway            = { min = 1, max = 1 }
    dashboard          = { min = 1, max = 2 }
    model_hub          = { min = 1, max = 2 }
    opa                = { min = 1, max = 1 }
    economics          = { min = 1, max = 2 }
    action_item_engine = { min = 1, max = 1 } # DO NOT raise past 1 — see description
    control_plane      = { min = 1, max = 1 } # DO NOT raise past 1 — see description
  }

  validation {
    condition     = length(setsubtract(["gateway", "dashboard", "model_hub", "opa", "economics", "action_item_engine", "control_plane"], keys(var.containers_scale))) == 0
    error_message = "containers_scale must define all seven keys: gateway, dashboard, model_hub, opa, economics, action_item_engine, control_plane."
  }
}

###############################################################################
# Containers — runtime config injection. See ../azure/variables.tf for the
# same naming convention: *_secrets keys are lowercase-hyphenated and mapped
# to SECRETS_MANAGER ARNs, injected as container "secrets" (not "environment")
# entries so values never appear in the task definition or Terraform state
# in plaintext beyond the ARN reference.
###############################################################################

variable "gateway_env" {
  description = "Plain (non-secret) environment variables for the gateway task."
  type        = map(string)
  default     = {}
}

variable "gateway_secrets" {
  description = "Secret env vars for the gateway task, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY, stored in Secrets Manager."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "model_hub_env" {
  description = "Plain (non-secret) environment variables for the model-hub task."
  type        = map(string)
  default     = {}
}

variable "model_hub_secrets" {
  description = "Secret env vars for the model-hub task, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY, stored in Secrets Manager. model-hub calls back into the gateway with the master key, so this must not be a plaintext model_hub_env entry."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "dashboard_secrets" {
  description = "Secret env vars for the dashboard task. Keys must be \"neuro-database-url\" and/or \"auth-session-secret\"."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "economics_env" {
  description = "Plain (non-secret) environment variables for the economics task, e.g. { \"langfuse-host\" = \"...\" } -> LANGFUSE_HOST."
  type        = map(string)
  default     = {}
}

variable "economics_secrets" {
  description = "Secret env vars for the economics task. Keys: \"database-url\" (required) -> DATABASE_URL, \"database-pooler-url\" (optional) -> DATABASE_POOLER_URL, \"langfuse-public-key\" (required) -> LANGFUSE_PUBLIC_KEY, \"langfuse-secret-key\" (required) -> LANGFUSE_SECRET_KEY."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "action_item_engine_env" {
  description = "Plain (non-secret) environment variables for the action-item-engine task, e.g. { \"litellm-url\" = \"...\" } -> LITELLM_URL. Do NOT set ECONOMICS_SERVICE_URL here — modules/containers wires it automatically to economics' internal Cloud Map address and will override any value passed through this map."
  type        = map(string)
  default     = {}
}

variable "action_item_engine_secrets" {
  description = "Secret env vars for the action-item-engine task. Keys: \"database-url\" -> DATABASE_URL, \"litellm-master-key\" -> LITELLM_MASTER_KEY, \"langfuse-public-key\" -> LANGFUSE_PUBLIC_KEY, \"langfuse-secret-key\" -> LANGFUSE_SECRET_KEY (all required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "control_plane_env" {
  description = "Plain (non-secret) environment variables for the control-plane task, e.g. { \"litellm-url\" = \"...\", \"run-migrations-on-startup\" = \"true\" } -> LITELLM_URL / RUN_MIGRATIONS_ON_STARTUP."
  type        = map(string)
  default     = {}
}

variable "control_plane_secrets" {
  description = "Secret env vars for the control-plane task. Keys: \"database-url\" -> DATABASE_URL (also consumed by the Dockerfile CMD's `alembic upgrade head` at container startup), \"litellm-master-key\" -> LITELLM_MASTER_KEY (both required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

###############################################################################
# CI/CD (CodeBuild) — builds+pushes 6 of the 7 service images (opa is a
# public upstream image, not built here) and best-effort rolls the matching
# ECS service. See modules/cicd/main.tf's header comment and ./README.md's
# known-gaps section for the one-time manual CodeStar Connections
# authorization this requires.
###############################################################################

variable "enable_cicd" {
  description = "Provision the cicd module (CodeBuild projects + shared CodeStar Connection + webhooks)."
  type        = bool
  default     = true
}

variable "github_repository" {
  description = "GitHub \"owner/repo\" this CI/CD pipeline builds from, via the shared CodeStar Connection."
  type        = string
  default     = "CTS-Retail-Intern-25/agent-economics-platform"
}

variable "deploy_branch" {
  description = "Branch that triggers a build+push (and best-effort ECS redeploy) when pushed."
  type        = string
  default     = "release/production"
}

###############################################################################
# Secrets Manager seed values. Leave empty to create secrets only and seed
# out-of-band. NEVER commit real values — pass via tfvars/env/CI.
###############################################################################

variable "app_secrets" {
  description = "Map of Secrets Manager secret name => value, general-purpose seed for out-of-band consumers. Empty values are skipped."
  type        = map(string)
  sensitive   = true
  default     = {}
}
