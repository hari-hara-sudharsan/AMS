###############################################################################
# AEP — GCP root module. NO VM: every service is a container image, built +
# pushed by Cloud Build (./modules/cicd) and run entirely on Cloud Run v2
# (./modules/containers) — network core + Secret Manager + Cloud Run v2 x 8
# (gateway/opa/model-hub/dashboard + economics/action-item-engine/
# control-plane, all internal-only except gateway/model-hub/dashboard) +
# Cloud Armor fronting the dashboard's own serverless NEG (no VM/global-LB to
# front anymore) + Cloud Build triggers for the 6 buildable services. See
# ../azure/README.md's ported-clouds table for the resource map, and
# ./README.md for this port's specific deltas from that map.
#
# STATUS: not yet deployed anywhere, not validated (no terraform CLI was
# available to the environment that authored this). See ./README.md.
###############################################################################

locals {
  tags = merge(var.tags, { environment = var.environment })
}

module "network" {
  source       = "./modules/network"
  name_prefix  = var.name_prefix
  project_id   = var.project_id
  region       = var.region
  subnet_cidrs = var.subnet_cidrs
  tags         = local.tags
}

module "secrets" {
  source      = "./modules/secrets"
  name_prefix = var.name_prefix
  secrets     = var.app_secrets
  tags        = local.tags
}

module "containers" {
  source                     = "./modules/containers"
  name_prefix                = var.name_prefix
  project_id                 = var.project_id
  region                     = var.region
  network_id                 = module.network.network_id
  containers_subnet_name     = module.network.subnet_names["containers"]
  artifact_registry_url      = var.artifact_registry_url
  gateway_image              = var.gateway_image
  model_hub_image            = var.model_hub_image
  dashboard_image            = var.dashboard_image
  opa_image                  = var.opa_image
  economics_image            = var.economics_image
  action_item_engine_image   = var.action_item_engine_image
  control_plane_image        = var.control_plane_image
  scale                      = var.containers_scale
  gateway_env                = var.gateway_env
  gateway_secrets            = var.gateway_secrets
  model_hub_env              = var.model_hub_env
  model_hub_secrets          = var.model_hub_secrets
  dashboard_secrets          = var.dashboard_secrets
  economics_env              = var.economics_env
  economics_secrets          = var.economics_secrets
  action_item_engine_env     = var.action_item_engine_env
  action_item_engine_secrets = var.action_item_engine_secrets
  control_plane_env          = var.control_plane_env
  control_plane_secrets      = var.control_plane_secrets
  tags                       = local.tags
}

module "cicd" {
  source                      = "./modules/cicd"
  name_prefix                 = var.name_prefix
  project_id                  = var.project_id
  region                      = var.region
  artifact_registry_url       = var.artifact_registry_url
  deploy_branch               = var.deploy_branch
  repo_https_url              = var.repo_https_url
  github_pat                  = var.github_pat
  github_app_installation_id  = var.github_app_installation_id
  tags                        = local.tags

  # The final step of each trigger's inline build does `gcloud run deploy
  # <service>`, and this module's IAM bindings scope run.developer to those
  # services by name — both need the Cloud Run services to exist first.
  depends_on = [module.containers]
}
