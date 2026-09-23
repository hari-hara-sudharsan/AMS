variable "name_prefix" { type = string }

variable "github_repository" {
  description = "GitHub \"owner/repo\" all 6 CodeBuild projects build from, via the shared CodeStar Connection."
  type        = string
}

variable "deploy_branch" {
  description = "Branch each project's webhook filters PUSH events on."
  type        = string
}

variable "ecr_repository_url" {
  description = "Existing ECR registry host (account.dkr.ecr.region.amazonaws.com) each project pushes its image to."
  type        = string
}

variable "cluster_name" {
  description = "ECS cluster name (module.containers.cluster_name) — used to scope the post_build ecs:UpdateService call and its IAM resource ARN."
  type        = string
}

variable "ecs_service_names" {
  description = "Map of service key (gateway/opa/model_hub/dashboard/economics/action_item_engine/control_plane) => actual ECS service name (module.containers.ecs_service_names). Only the 6 buildable keys are read here — opa is a public upstream image, never built."
  type        = map(string)
}

# Image vars — read only to derive each service's ECR repo NAME (the part
# before the ":tag"), so the buildspec always pushes to the exact same repo
# the corresponding modules/containers task definition pulls from, without
# duplicating/hardcoding that repo name a second time in this module.
variable "gateway_image" { type = string }
variable "model_hub_image" { type = string }
variable "dashboard_image" { type = string }
variable "economics_image" { type = string }
variable "action_item_engine_image" { type = string }
variable "control_plane_image" { type = string }

variable "tags" { type = map(string) }
