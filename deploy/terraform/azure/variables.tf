###############################################################################
# Core / subscription
###############################################################################

variable "subscription_id" {
  description = "Target Azure subscription ID."
  type        = string
  default     = "5abba827-2909-42b3-9526-76435cb101e9" # Retail Biz Observability
}

variable "location" {
  description = "Azure region for all resources."
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource group to create/use for the AEP stack. Use a NEW name (e.g. agent-economics-dev) to spin up an isolated copy."
  type        = string
  default     = "agent-economics"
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

variable "vnet_address_space" {
  description = "VNet CIDR (matches live vnet-aep-eastus)."
  type        = list(string)
  default     = ["10.20.0.0/16"]
}

variable "subnet_prefixes" {
  description = "Per-subnet CIDRs. Defaults match the live environment exactly. Must contain exactly the keys appgw/app/pe/func/aca — main.tf's modules index this map directly by those names. NOTE: 'app' and 'func' are no longer consumed by any module (no VM, no deploy-bridge Function) — kept for now so subnet_prefixes' shape stays stable across this redesign; a future pass may drop them."
  type        = map(string)
  default = {
    appgw = "10.20.1.0/24" # Application Gateway
    app   = "10.20.2.0/24" # unused since the no-VM redesign (kept for shape stability)
    pe    = "10.20.3.0/24" # private endpoints
    func  = "10.20.4.0/24" # unused since deploy_bridge was removed (kept for shape stability)
    aca   = "10.20.8.0/23" # Container Apps env (App delegation, needs /23)
  }

  validation {
    condition     = length(setsubtract(["appgw", "app", "pe", "func", "aca"], keys(var.subnet_prefixes))) == 0
    error_message = "subnet_prefixes must define all five keys: appgw, app, pe, func, aca."
  }
}

###############################################################################
# Public ingress (Application Gateway)
###############################################################################

variable "frontend_dns_label" {
  description = "Public DNS label -> <label>.<region>.cloudapp.azure.com."
  type        = string
  default     = "agent-economics-dashboard"
}

variable "enable_app_gateway" {
  description = "Provision the Application Gateway WAF_v2 in front of the dashboard Container App (repointed by FQDN — see modules/appgw). The dashboard is also reachable directly via ACA ingress without this WAF layer, so this is optional."
  type        = bool
  default     = true
}

###############################################################################
# External resources (NOT created here — referenced by data sources)
###############################################################################

variable "acr_name" {
  description = "Existing Azure Container Registry that holds the app images."
  type        = string
  default     = "cneplatformacr"
}

variable "acr_resource_group" {
  description = "Resource group of the existing ACR."
  type        = string
  default     = "rdm-2436"
}

variable "postgres_server_name" {
  description = "Existing Postgres flexible server (control state). Referenced for its FQDN only."
  type        = string
  default     = "agent-economics-db"
}

variable "postgres_resource_group" {
  description = "Resource group of the existing Postgres server."
  type        = string
  default     = "agentic-com-rg"
}

###############################################################################
# Container Apps — images & sizing
###############################################################################

variable "gateway_image" {
  description = "AEP LiteLLM gateway image (ACR-relative or full ref)."
  type        = string
  default     = "aep/gateway:v10"
}

variable "model_hub_image" {
  description = "Model hub / compressor image (LLMLingua-2 + DeBERTa)."
  type        = string
  default     = "aep/model-hub:v2"
}

variable "dashboard_image" {
  description = "Dashboard image tag. Set a concrete tag for a fresh spin-up."
  type        = string
  default     = "aep-dashboard:latest"
}

variable "opa_image" {
  description = "OPA policy engine image (public upstream image, no Dockerfile in this repo, not built by modules/cicd)."
  type        = string
  default     = "openpolicyagent/opa:1.17.1"
}

variable "economics_image" {
  description = "Economics service image (services/economics/Dockerfile, built by modules/cicd)."
  type        = string
  default     = "aep/economics:latest"
}

variable "action_item_engine_image" {
  description = "Action-item-engine service image (services/action-item-engine/Dockerfile, built by modules/cicd)."
  type        = string
  default     = "aep/action-item-engine:latest"
}

variable "control_plane_image" {
  description = "Control-plane service image (services/control-plane/Dockerfile, built by modules/cicd). Runs `alembic upgrade head` at container startup."
  type        = string
  default     = "aep/control-plane:latest"
}

variable "container_apps_scale" {
  description = "min/max replica bounds per app. Must contain exactly the keys gateway/dashboard/model_hub/opa/economics/action_item_engine/control_plane — modules/container_apps indexes this map directly by those names."
  type = map(object({
    min = number
    max = number
  }))
  default = {
    gateway            = { min = 1, max = 1 }
    dashboard          = { min = 1, max = 2 }
    model_hub          = { min = 1, max = 2 }
    opa                = { min = 1, max = 1 }
    economics          = { min = 1, max = 1 }
    # action_item_engine's AsyncIOScheduler explicitly requires exactly ONE
    # running instance — do not raise max above 1.
    action_item_engine = { min = 1, max = 1 }
    # First pass: kept at 1/1 for simplicity/consistency with the others above.
    control_plane      = { min = 1, max = 1 }
  }

  validation {
    condition     = length(setsubtract(["gateway", "dashboard", "model_hub", "opa", "economics", "action_item_engine", "control_plane"], keys(var.container_apps_scale))) == 0
    error_message = "container_apps_scale must define all seven keys: gateway, dashboard, model_hub, opa, economics, action_item_engine, control_plane."
  }
}

###############################################################################
# Container Apps — runtime config injection.
#
# These map 1:1 to modules/container_apps's *_env/*_secrets inputs. Without
# them the apps come up with NO env/secrets at all (they exist purely so an
# operator can wire them from tfvars/CI).
#
# Naming convention (module-internal, do not change): *_secrets keys are
# lowercase-hyphenated (e.g. "litellm-master-key") — the module upper-cases
# and underscores them into the container's env var name at apply time
# (LITELLM_MASTER_KEY). dashboard_secrets keys must be exactly
# "neuro-database-url" / "auth-session-secret" (see modules/container_apps's
# dashboard_secret_env map) — passing the *_KV_secrets uppercase-hyphen names
# here will silently no-op, not error.
###############################################################################

variable "gateway_env" {
  description = "Plain (non-secret) environment variables for the gateway container app."
  type        = map(string)
  default     = {}
}

variable "gateway_secrets" {
  description = "Secret env vars for the gateway container app, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY. Pass via -var-file/CI, never commit."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "model_hub_env" {
  description = "Plain (non-secret) environment variables for the model-hub container app."
  type        = map(string)
  default     = {}
}

variable "model_hub_secrets" {
  description = "Secret env vars for the model-hub container app, e.g. { \"litellm-master-key\" = \"sk-...\" } -> LITELLM_MASTER_KEY."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "dashboard_secrets" {
  description = "Secret env vars for the dashboard container app. Keys must be \"neuro-database-url\" and/or \"auth-session-secret\" (see modules/container_apps)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "economics_env" {
  description = "Plain env vars for the economics container app, e.g. LANGFUSE_HOST (optional)."
  type        = map(string)
  default     = {}
}

variable "economics_secrets" {
  description = "Secret env vars for the economics container app: database-url (required), database-pooler-url (optional), langfuse-public-key (required), langfuse-secret-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "action_item_engine_env" {
  description = "Plain env vars for the action-item-engine container app. ECONOMICS_SERVICE_URL and LITELLM_URL are auto-derived by modules/container_apps and don't need to be set here."
  type        = map(string)
  default     = {}
}

variable "action_item_engine_secrets" {
  description = "Secret env vars for the action-item-engine container app: database-url (required), litellm-master-key (required), langfuse-public-key (required), langfuse-secret-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

variable "control_plane_env" {
  description = "Plain env vars for the control-plane container app, e.g. run-migrations-on-startup. LITELLM_URL is auto-derived by modules/container_apps and doesn't need to be set here."
  type        = map(string)
  default     = {}
}

variable "control_plane_secrets" {
  description = "Secret env vars for the control-plane container app: database-url (required, also used for its own `alembic upgrade head` at startup), litellm-master-key (required)."
  type        = map(string)
  sensitive   = true
  default     = {}
}

###############################################################################
# CI/CD (ACR Tasks)
###############################################################################

variable "github_repo_url" {
  description = "HTTPS clone URL of this repo, used as the ACR Task git build context for all 6 buildable services."
  type        = string
  default     = "https://github.com/CTS-Retail-Intern-25/agent-economics-platform.git"
}

variable "deploy_branch" {
  description = "Branch each ACR Task's git context + source trigger builds from."
  type        = string
  default     = "main"
}

variable "github_pat_token" {
  description = "GitHub Personal Access Token (repo scope) ACR Tasks uses for the git build context and the source_trigger webhook auth. REQUIRED, no default — pass via -var-file/CI, never commit."
  type        = string
  sensitive   = true
}

###############################################################################
# Key Vault secrets (seed values). Leave empty to create the vault only and
# seed secrets out-of-band. NEVER commit real values — pass via tfvars/env/CI.
###############################################################################

variable "kv_secrets" {
  description = "Map of Key Vault secret name => value. Empty values are skipped."
  type        = map(string)
  sensitive   = true
  default     = {}
}
