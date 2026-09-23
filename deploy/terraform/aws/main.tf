###############################################################################
# AEP — AWS root module. Ports the Azure stack's topology: network core +
# Secrets Manager + ECS Fargate (gateway/opa/model-hub/dashboard/economics/
# action-item-engine/control-plane, 7 services, each with its own ALB where
# it needs one) + a cicd module (CodeBuild) that builds+pushes 6 of those 7
# images and best-effort rolls the matching ECS service. See ../azure/
# README.md's ported-clouds table for the resource map.
#
# HISTORY: this module used to also provision a backend EC2 VM
# (modules/vm_backend) that cloned the repo and built+ran economics/
# action-item-engine/control-plane itself via docker-compose, plus an
# ALB+WAF fronting it (modules/ingress) and a push-webhook Lambda
# (modules/deploy_bridge) that SSM-ran deploy.sh on that VM. All three were
# deleted: every service is now a pre-built container image run by ECS
# Fargate, built by the new cicd module instead of on-box. See ./README.md's
# known-gaps section.
#
# STATUS: not yet deployed anywhere, not validated (no terraform CLI was
# available to the environment that authored this). See ./README.md.
###############################################################################

locals {
  tags = merge(var.tags, { environment = var.environment })
}

module "network" {
  source              = "./modules/network"
  name_prefix         = var.name_prefix
  region              = var.region
  vpc_cidr            = var.vpc_cidr
  subnet_cidrs        = var.subnet_cidrs
  public_subnet_cidrs = var.public_subnet_cidrs
  availability_zones  = var.availability_zones
  tags                = local.tags
}

module "secrets" {
  source      = "./modules/secrets"
  name_prefix = var.name_prefix
  secrets     = var.app_secrets
  tags        = local.tags
}

module "containers" {
  source                        = "./modules/containers"
  name_prefix                   = var.name_prefix
  vpc_id                        = module.network.vpc_id
  containers_subnet_id          = module.network.subnet_ids["containers"]
  containers_security_group_id  = module.network.security_group_ids["containers"]
  public_subnet_ids             = module.network.public_subnet_ids
  alb_security_group_id         = module.network.security_group_ids["public"]
  ecr_repository_url            = var.ecr_repository_url
  gateway_image                 = var.gateway_image
  model_hub_image               = var.model_hub_image
  dashboard_image               = var.dashboard_image
  opa_image                     = var.opa_image
  economics_image                = var.economics_image
  action_item_engine_image       = var.action_item_engine_image
  control_plane_image            = var.control_plane_image
  scale                         = var.containers_scale
  gateway_env                   = var.gateway_env
  gateway_secrets                = var.gateway_secrets
  model_hub_env                 = var.model_hub_env
  model_hub_secrets              = var.model_hub_secrets
  dashboard_secrets              = var.dashboard_secrets
  economics_env                   = var.economics_env
  economics_secrets                = var.economics_secrets
  action_item_engine_env          = var.action_item_engine_env
  action_item_engine_secrets       = var.action_item_engine_secrets
  control_plane_env               = var.control_plane_env
  control_plane_secrets            = var.control_plane_secrets
  tags                          = local.tags
}

module "cicd" {
  source                    = "./modules/cicd"
  count                     = var.enable_cicd ? 1 : 0
  name_prefix               = var.name_prefix
  github_repository         = var.github_repository
  deploy_branch             = var.deploy_branch
  ecr_repository_url        = var.ecr_repository_url
  cluster_name              = module.containers.cluster_name
  ecs_service_names         = module.containers.ecs_service_names
  gateway_image             = var.gateway_image
  model_hub_image           = var.model_hub_image
  dashboard_image           = var.dashboard_image
  economics_image           = var.economics_image
  action_item_engine_image  = var.action_item_engine_image
  control_plane_image       = var.control_plane_image
  tags                      = local.tags
}
