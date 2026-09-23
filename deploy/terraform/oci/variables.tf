###############################################################################
# Core / tenancy
###############################################################################

variable "tenancy_ocid" {
  description = "OCID of the OCI tenancy."
  type        = string
}

variable "compartment_ocid" {
  description = "OCID of the compartment to create all AEP resources in."
  type        = string
}

variable "region" {
  description = "OCI region for all resources."
  type        = string
  default     = "us-ashburn-1"
}

variable "name_prefix" {
  description = "Short prefix for resource names. Change per environment to avoid collisions (e.g. aepdev)."
  type        = string
  default     = "aep"
}

variable "environment" {
  description = "Environment label (prod|dev|staging). Applied as a freeform tag and usable in names."
  type        = string
  default     = "prod"

  validation {
    condition     = contains(["prod", "dev", "staging"], var.environment)
    error_message = "environment must be one of: prod, dev, staging."
  }
}

variable "tags" {
  description = "Freeform tags applied to every resource (OCI defined-tags are out of scope here — freeform only, to keep this a straight port)."
  type        = map(string)
  default = {
    project = "agent-economics-platform"
    managed = "terraform"
  }
}

###############################################################################
# Network
###############################################################################

variable "vcn_cidr" {
  description = "VCN CIDR."
  type        = string
  default     = "10.50.0.0/16"
}

variable "subnet_cidrs" {
  description = "Per-subnet CIDRs. Must contain exactly the keys lb/app/containers/func/data — main.tf's modules index this map directly by those names. All subnets here are REGIONAL (not AD-scoped) — OCI's VCN model supports this natively, unlike AWS which requires >=2 AZs for its ALB. NOTE: app/func are now unused now that the VM and deploy-bridge Function are gone, but are kept in this map (and the network module still creates them) to avoid a disruptive subnet-layout renumbering in this redesign — see ./README.md."
  type        = map(string)
  default = {
    lb         = "10.50.1.0/24" # public — Load Balancer
    app        = "10.50.2.0/24" # unused since the VM was removed; reserved
    containers = "10.50.8.0/23" # Container Instances (needs a larger block)
    func       = "10.50.4.0/24" # unused since the deploy-bridge Function was removed; reserved
    data       = "10.50.3.0/24" # reserved for a future DB System / Autonomous DB, unused today
  }

  validation {
    condition     = length(setsubtract(["lb", "app", "containers", "func", "data"], keys(var.subnet_cidrs))) == 0
    error_message = "subnet_cidrs must define all five keys: lb, app, containers, func, data."
  }
}

###############################################################################
# External resources (NOT created here — referenced by variables)
###############################################################################

variable "ocir_repository_url" {
  description = "Existing OCIR registry host (region.ocir.io/tenancy-namespace/repo) that holds the app images. Also the push target for the cicd module's build pipelines."
  type        = string
}

variable "ocir_pull_secret" {
  description = "Docker config JSON (base64, as OCI Container Instances' image_pull_secrets expects) for pulling private OCIR images. Leave empty if images are public."
  type        = string
  sensitive   = true
  default     = ""
}

variable "postgres_connection_string" {
  description = "Existing Postgres connection string (OCI Database or external), referenced only. Leave empty if not yet provisioned."
  type        = string
  default     = ""
}

###############################################################################
# Containers — images & sizing. NOTE: OCI Container Instances have NO native
# min/max replica autoscaling (confirmed capability gap vs. Azure Container
# Apps) — containers_scale is accepted for interface parity with the other
# 3 ports but has NO effect: exactly one instance per app is always created.
# See ./README.md.
###############################################################################

variable "gateway_image" {
  description = "AEP LiteLLM gateway image (OCIR-relative repo:tag). Built by the cicd module from services/gateway/Dockerfile."
  type        = string
  default     = "aep/gateway:v10"
}

variable "model_hub_image" {
  description = "Model hub image (LLMLingua-2 + DeBERTa) — this is the compressor service (services/compressor/Dockerfile); \"model_hub\" is this port's pre-existing resource/variable naming, confirmed correct, kept as-is. Built by the cicd module."
  type        = string
  default     = "aep/model-hub:v2"
}

variable "dashboard_image" {
  description = "Dashboard image tag. Built by the cicd module from apps/dashboard/Dockerfile."
  type        = string
  default     = "aep-dashboard:latest"
}

variable "opa_image" {
  description = "OPA policy engine image (public, not in OCIR, NOT built by the cicd module — no Dockerfile for it in this repo)."
  type        = string
  default     = "openpolicyagent/opa:1.17.1"
}

variable "economics_image" {
  description = "Economics service image (OCIR-relative repo:tag). Built by the cicd module from services/economics/Dockerfile. Internal-only Container Instance — no LB backend."
  type        = string
  default     = "aep/economics:latest"
}

variable "action_item_engine_image" {
  description = "Action Item Engine image (OCIR-relative repo:tag). Built by the cicd module from services/action-item-engine/Dockerfile. Internal-only Container Instance — no LB backend."
  type        = string
  default     = "aep/action-item-engine:latest"
}

variable "control_plane_image" {
  description = "Control Plane image (OCIR-relative repo:tag). Built by the cicd module from services/control-plane/Dockerfile. Internal-only Container Instance — no LB backend. Its Dockerfile CMD already runs `alembic upgrade head` before uvicorn."
  type        = string
  default     = "aep/control-plane:latest"
}

variable "containers_scale" {
  description = "Accepted for interface parity with the other 3 ports (min/max keys required). Has NO effect on OCI — see the NOTE above and ./README.md."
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
    action_item_engine  = { min = 1, max = 1 }
    control_plane       = { min = 1, max = 1 }
  }

  validation {
    condition     = length(setsubtract(["gateway", "dashboard", "model_hub", "opa", "economics", "action_item_engine", "control_plane"], keys(var.containers_scale))) == 0
    error_message = "containers_scale must define all seven keys: gateway, dashboard, model_hub, opa, economics, action_item_engine, control_plane."
  }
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
variable "dashboard_secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "economics_env" {
  description = "Plain env vars for the economics Container Instance (DATABASE_URL, LANGFUSE_* etc). Same no-secret-reference caveat as gateway_secrets/dashboard_secrets — see ./README.md's known gaps. Kept as a single plain map (not split env/secrets) since this service's whole env is operationally secret-shaped (DB URL, Langfuse keys) and OCI offers no secret-ref mechanism to justify splitting the interface here."
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "action_item_engine_env" {
  description = "Plain env vars for the action-item-engine Container Instance (DATABASE_URL, LITELLM_MASTER_KEY, LANGFUSE_* etc). ECONOMICS_SERVICE_URL is wired automatically by modules/containers to the economics Container Instance's private IP — do not set it here, any value passed is overridden."
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "control_plane_env" {
  description = "Plain env vars for the control-plane Container Instance (DATABASE_URL, LITELLM_MASTER_KEY, LITELLM_URL, RUN_MIGRATIONS_ON_STARTUP etc)."
  type      = map(string)
  sensitive = true
  default   = {}
}

###############################################################################
# CI/CD — OCI DevOps Build Pipelines (module "cicd"). Builds+pushes 6 service
# images (economics, action_item_engine, control_plane, model_hub/compressor,
# dashboard, gateway) to OCIR on push to var.deploy_branch. opa is excluded —
# it has no Dockerfile in this repo (public upstream image only).
###############################################################################

variable "github_pat" {
  description = "GitHub Personal Access Token with read access to this repo, stored in this port's Vault (via the secrets module, alongside var.app_secrets — see main.tf) and used by the cicd module's oci_devops_connection (type GITHUB_ACCESS_TOKEN) to authenticate OCI DevOps' pull of source on push. REQUIRED — no default. NEVER commit a real value; pass via tfvars/env/CI. Unlike AWS CodeStar Connections or GCP Cloud Build's GitHub App, OCI's GitHub connection needs NO manual browser-based authorization step — it's fully created by Terraform via this PAT."
  type        = string
  sensitive   = true

  validation {
    condition     = trimspace(var.github_pat) != ""
    error_message = "github_pat must not be empty — it is required for module.secrets to create the Vault secret the cicd module's oci_devops_connection references."
  }
}

variable "deploy_branch" {
  description = "Branch that triggers a cicd build+push when pushed (each service's oci_devops_trigger filters on this branch plus its own directory)."
  type        = string
  default     = "release/production"
}

###############################################################################
# Vault secrets seed values. Leave empty to create the vault only and seed
# out-of-band. NEVER commit real values — pass via tfvars/env/CI.
###############################################################################

variable "app_secrets" {
  description = "Map of Vault secret name => value. Empty values are skipped. (No VM's deploy.sh consumes these anymore — this is a seed-only Vault, out-of-band consumption is on the reader.)"
  type        = map(string)
  sensitive   = true
  default     = {}
}
