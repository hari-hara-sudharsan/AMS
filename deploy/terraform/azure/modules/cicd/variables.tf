variable "name_prefix" { type = string }
variable "acr_id" { type = string }
variable "github_repo_url" {
  description = "HTTPS clone URL of the repo (used as the ACR Task git build context)."
  type        = string
}
variable "deploy_branch" {
  description = "Branch each ACR Task's git context + source trigger watches."
  type        = string
}
variable "github_pat_token" {
  description = "GitHub Personal Access Token (repo scope) ACR Tasks uses both to pull the git build context and to authenticate the source_trigger webhook. REQUIRED, no default — pass via -var-file/CI, never commit."
  type        = string
  sensitive   = true
}
variable "tags" { type = map(string) }
