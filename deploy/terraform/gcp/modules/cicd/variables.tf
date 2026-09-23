variable "name_prefix" { type = string }
variable "project_id" { type = string }
variable "region" { type = string }
variable "artifact_registry_url" { type = string }

variable "deploy_branch" {
  description = "Branch that triggers a build+push (+ best-effort redeploy) when pushed."
  type        = string
}

variable "repo_https_url" {
  description = "HTTPS clone URL of the GitHub repo, e.g. https://github.com/org/repo.git. Used by google_cloudbuildv2_repository's remote_uri."
  type        = string
}

variable "github_pat" {
  description = "GitHub PAT (classic, `repo` scope) used to bootstrap the Cloud Build GitHub connection's authorizer credential. Required — google_cloudbuildv2_connection cannot be created without one. Stored in Secret Manager, never inlined into Cloud Build config or logs."
  type        = string
  sensitive   = true
}

variable "github_app_installation_id" {
  description = <<-EOT
    GitHub App installation ID for the "Google Cloud Build" GitHub App on this
    repo's org/user. Leave null on first apply: Terraform creates the
    connection resource in a PENDING_USER_OAUTH/PENDING_INSTALL_APP state and
    this module's `github_connection_installation_uri` output surfaces the
    console URL to complete the one-time install/authorize handshake by hand
    (Terraform cannot complete GitHub's OAuth/App-install flow itself — see
    ../../README.md's known gaps). After installing, note the installation ID
    GitHub/GCP assigns, set this var, and re-apply.
  EOT
  type        = number
  default     = null
}

variable "tags" { type = map(string) }
