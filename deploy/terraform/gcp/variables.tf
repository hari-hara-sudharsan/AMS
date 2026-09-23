###############################################################################
# Core / project
###############################################################################

variable "project_id" {
  description = "Target GCP project ID."
  type        = string
}

variable "region" {
  description = "GCP region for all resources."
  type        = string
  default     = "us-east1"
}

variable "name_prefix" {
  description = "Short prefix for resource names. Change per environment to avoid global-name collisions (e.g. aepdev)."
  type        = string
  default     = "aep"
}

variable "environment" {
  description = "Environment label (prod|dev|staging). Applied as a label and usable in names."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["prod", "dev", "staging"], var.environment)
    error_message = "environment must be one of: prod, dev, staging."
  }
}

variable "tags" {
  description = "Labels applied to every resource (GCP calls these 'labels', kept as 'tags' to match the other three ports' variable name)."
  type        = map(string)
  default = {
    project = "agent-economics-platform"
    managed = "terraform"
  }
}

###############################################################################
# Network
###############################################################################

variable "vpc_cidr_hint" {
  description = "Documentation only — GCP custom-mode VPC subnets are each independently CIDR'd below; there is no single VPC-wide CIDR block like Azure/AWS."
  type        = string
  default     = "10.40.0.0/16"
}

variable "subnet_cidrs" {
  description = "Per-subnet CIDRs. Must contain exactly the keys app/containers/func/data — main.tf's modules index this map directly by those names. No 'public' subnet is needed: GCP's classic global external HTTP(S) LB (now fronting the dashboard's serverless NEG in modules/containers/cloud_armor.tf, no VM left to front) reserves a global IP + forwarding rule directly, it doesn't own a subnet the way an AWS ALB or Azure App Gateway does."
  type        = map(string)
  default = {
    app        = "10.40.2.0/24" # reserved; no VM occupies this subnet anymore, kept for interface parity / future use
    containers = "10.40.8.0/23" # Serverless VPC Access connector range (needs a larger block)
    func       = "10.40.4.0/24" # reserved for a future VPC-attached Cloud Function, unused today
    data       = "10.40.3.0/24" # reserved for a future Cloud SQL private IP, unused today
  }

  validation {
    condition     = length(setsubtract(["app", "containers", "func", "data"], keys(var.subnet_cidrs))) == 0
    error_message = "subnet_cidrs must define all four keys: app, containers, func, data."
  }
}

###############################################################################
# External resources (NOT created here — referenced by data sources/variables)
###############################################################################

variable "artifact_registry_url" {
  description = "Existing Artifact Registry host (region-docker.pkg.dev/project/repo) that holds the app images."
  type        = string
}

variable "postgres_connection_name" {
  description = "Existing Cloud SQL instance connection name, referenced only. Leave empty if not yet provisioned."
  type        = string
  default     = ""
}

###############################################################################
# Containers — images & sizing
###############################################################################

variable "gateway_image" {
  description = "AEP LiteLLM gateway image (Artifact-Registry-relative repo:tag)."
  type        = string
  default     = "aep/gateway:v10"
}

variable "model_hub_image" {
  description = "Model hub image (LLMLingua-2 + DeBERTa)."
  type        = string
  default     = "aep/model-hub:v2"
}

variable "dashboard_image" {
  description = "Dashboard image tag."
  type        = string
  default     = "aep-dashboard:latest"
}

variable "opa_image" {
  description = "OPA policy engine image (public, not in Artifact Registry)."
  type        = string
  default     = "openpolicyagent/opa:1.17.1"
}

variable "economics_image" {
  description = "Economics service image (Artifact-Registry-relative repo:tag), built+pushed by modules/cicd."
  type        = string
  default     = "aep/economics:latest"
}

variable "action_item_engine_image" {
  description = "Action-item-engine service image (Artifact-Registry-relative repo:tag), built+pushed by modules/cicd."
  type        = string
  default     = "aep/action-item-engine:latest"
}

variable "control_plane_image" {
  description = "Control-plane service image (Artifact-Registry-relative repo:tag), built+pushed by modules/cicd."
  type        = string
  default     = "aep/control-plane:latest"
}

variable "containers_scale" {
  description = "min/max instance-count bounds per app. Must contain exactly the keys gateway/dashboard/model_hub/opa/economics/action_item_engine/control_plane — modules/containers indexes this map directly by those names. economics/control_plane default to min=max=1 as a safe, conservative default for stateful-ish backend services (matching gateway's own treatment) — raise their max if you've verified they tolerate concurrent instances. action_item_engine's max=1 is NOT just a conservative default: it runs an in-process AsyncIOScheduler and MUST NEVER be scaled past 1 instance, or scheduled rules would double-run."
  type = map(object({
    min = number
    max = number
  }))
  default = {
    gateway             = { min = 1, max = 1 }
    dashboard           = { min = 1, max = 2 }
    model_hub           = { min = 1, max = 2 }
    opa                 = { min = 1, max = 1 }
    economics           = { min = 1, max = 1 }
    action_item_engine  = { min = 1, max = 1 } # do NOT raise max — single-worker scheduler constraint
    control_plane       = { min = 1, max = 1 }
  }

  validation {
    condition = length(setsubtract(
      ["gateway", "dashboard", "model_hub", "opa", "economics", "action_item_engine", "control_plane"],
      keys(var.containers_scale)
    )) == 0
    error_message = "containers_scale must define all seven keys: gateway, dashboard, model_hub, opa, economics, action_item_engine, control_plane."
  }
}

###############################################################################
# Containers — runtime config injection. Same naming convention as the other
# ports: *_secrets keys are lowercase-hyphenated, mapped to Secret Manager
# secrets and injected via Cloud Run's secret-env references (never as
# plaintext env vars).
###############################################################################

variable "gateway_env" {
  description = "Plain (non-secret) environment variables for the gateway service."
  type        = map(string)
  default     = {}
}

variable "gateway_secrets" {
  description = "Secret env vars for the gateway service, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY, stored in Secret Manager."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "model_hub_env" {
  description = "Plain (non-secret) environment variables for the model-hub service."
  type        = map(string)
  default     = {}
}

variable "model_hub_secrets" {
  description = "Secret env vars for the model-hub (compressor) service, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY, stored in Secret Manager."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "dashboard_secrets" {
  description = "Secret env vars for the dashboard service. Keys must be \"neuro-database-url\" and/or \"auth-session-secret\"."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "economics_env" {
  description = "Plain (non-secret) environment variables for economics, e.g. { LANGFUSE_HOST = \"https://us.cloud.langfuse.com\" }."
  type        = map(string)
  default     = {}
}

variable "economics_secrets" {
  description = "Secret env vars for economics: keys database-url (required) -> DATABASE_URL, database-pooler-url (optional) -> DATABASE_POOLER_URL, langfuse-public-key (required) -> LANGFUSE_PUBLIC_KEY, langfuse-secret-key (required) -> LANGFUSE_SECRET_KEY."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "action_item_engine_env" {
  description = "Plain (non-secret) environment variables for action-item-engine, beyond the computed ECONOMICS_SERVICE_URL/LITELLM_URL (see modules/containers/main.tf)."
  type        = map(string)
  default     = {}
}

variable "action_item_engine_secrets" {
  description = "Secret env vars for action-item-engine: keys litellm-master-key (required) -> LITELLM_MASTER_KEY, langfuse-public-key (required) -> LANGFUSE_PUBLIC_KEY, langfuse-secret-key (required) -> LANGFUSE_SECRET_KEY."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "control_plane_env" {
  description = "Plain (non-secret) environment variables for control-plane keyed by literal env var name, e.g. { RUN_MIGRATIONS_ON_STARTUP = \"true\" }. LITELLM_URL is computed (gateway's Cloud Run URI), not settable here."
  type        = map(string)
  default     = {}
}

variable "control_plane_secrets" {
  description = "Secret env vars for control-plane: keys database-url (required, also used by its `alembic upgrade head` startup step) -> DATABASE_URL, litellm-master-key (required) -> LITELLM_MASTER_KEY."
  type        = map(string)
  sensitive   = true
  default     = {}
}

###############################################################################
# CI/CD (Cloud Build) — see ./modules/cicd. Builds+pushes 6 of the 8 services
# (everything except opa, which runs a public upstream image with no
# Dockerfile in this repo) and best-effort redeploys each to Cloud Run.
###############################################################################

variable "repo_https_url" {
  description = "HTTPS clone URL of the GitHub repo, used by modules/cicd's google_cloudbuildv2_repository."
  type        = string
  default     = "https://github.com/CTS-Retail-Intern-25/agent-economics-platform.git"
}

variable "github_pat" {
  description = "GitHub PAT (classic, `repo` scope) that bootstraps the Cloud Build GitHub connection's authorizer credential. REQUIRED — no default. Stored in Secret Manager, never inlined into Cloud Build config. This alone does not finish wiring up the connection — see github_app_installation_id and ./README.md's known gaps."
  type        = string
  sensitive   = true
}

variable "github_app_installation_id" {
  description = "GitHub App installation ID for the \"Google Cloud Build\" GitHub App, obtained by completing a one-time manual install/authorize step in the console AFTER the first `terraform apply` (see modules/cicd's github_connection_installation_uri output and ./README.md's known gaps). Leave null until you've done that; Terraform cannot complete this handshake itself."
  type        = number
  default     = null
}

variable "deploy_branch" {
  description = "Branch that triggers a Cloud Build run (build+push+best-effort-redeploy) when pushed."
  type        = string
  default     = "release/production"
}

###############################################################################
# Secret Manager seed values. Leave empty to create secrets only and seed
# out-of-band. NEVER commit real values — pass via tfvars/env/CI.
###############################################################################

variable "app_secrets" {
  description = "Map of Secret Manager secret name => value, seeded for out-of-band consumption (e.g. manual bootstrapping). Empty values are skipped."
  type        = map(string)
  sensitive   = true
  default     = {}
}
