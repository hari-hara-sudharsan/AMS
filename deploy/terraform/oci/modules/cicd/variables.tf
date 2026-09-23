variable "name_prefix" { type = string }
variable "compartment_ocid" { type = string }

variable "ocir_repository_url" {
  description = "Existing OCIR registry host (region.ocir.io/tenancy-namespace/repo) — same value the containers module pulls images FROM; this module pushes TO it."
  type        = string
}

variable "github_pat_secret_id" {
  description = "OCID of the Vault secret holding the GitHub PAT (created by the root module from var.github_pat via modules/secrets — this module never sees the raw token, only the secret OCID, matching oci_devops_connection's access_token argument shape confirmed against the OCI Terraform provider docs)."
  type        = string
  sensitive   = true
}

variable "github_repository_url" {
  description = "HTTPS clone URL of the repo the build pipelines pull source from (GITHUB_ACCESS_TOKEN connections authenticate over HTTPS, unlike the deleted vm_backend's SSH deploy-key clone)."
  type        = string
  default     = "https://github.com/CTS-Retail-Intern-25/agent-economics-platform.git"
}

variable "deploy_branch" {
  description = "Branch each service's oci_devops_trigger filters on (PUSH events only)."
  type        = string
  default     = "release/production"
}

# ── Image tags — same variables the containers module consumes; passed here
# so each pipeline's BUILD stage knows what OCIR path to tag+push to via its
# build_spec.yaml (exposed to the build shell as the IMAGE_URL build
# pipeline parameter — see this module's main.tf).
###############################################################################
variable "economics_image" { type = string }
variable "action_item_engine_image" { type = string }
variable "control_plane_image" { type = string }
variable "model_hub_image" { type = string }
variable "dashboard_image" { type = string }
variable "gateway_image" { type = string }

# Build-runner image constant for the BUILD stage. Value follows the OCI
# DevOps documented convention (OLx_<ARCH>_STANDARD_<n>) but was NOT
# confirmed against a live pipeline run in this session (no OCI tenancy
# access) — verify before applying, same class of gap as this port's other
# unverified resource shapes. See ../../README.md.
variable "build_runner_image" {
  type    = string
  default = "OL7_X86_64_STANDARD_10"
}

variable "tags" { type = map(string) }
