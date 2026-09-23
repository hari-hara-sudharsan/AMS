###############################################################################
# AEP — root module. Fully-containerized reference architecture: network core
# + Key Vault + Container Apps (gateway/opa/model-hub/economics/
# action-item-engine/control-plane + dashboard) + an ACR-Tasks CI/CD module
# that builds and pushes 6 of those 8 images + an optional App Gateway WAF in
# front of the dashboard.
#
# NO-VM REDESIGN: this module used to also provision a backend VM
# (modules/vm_backend) that cloned the repo and ran docker-compose to BUILD
# and run economics/action-item-engine/control-plane itself, plus a
# deploy-bridge Azure Function that ran `az vm run-command` against it to
# trigger redeploys. Both are gone — every service is now a container image,
# built by modules/cicd (ACR Tasks) and run by modules/container_apps. See
# README.md's "no-VM redesign" section for the full rationale; this is a
# change to THIS Terraform module only — the org's actual live deployment
# (deploy/infra/main.bicep + deploy/vm/ + deploy/functions/deploy-bridge/) is
# unrelated and unchanged.
#
# Spin up an isolated copy by overriding resource_group_name + name_prefix
# (+ frontend_dns_label + globally-unique names) in a tfvars file.
###############################################################################

locals {
  tags = merge(var.tags, { environment = var.environment })
}

resource "azurerm_resource_group" "aep" {
  name     = var.resource_group_name
  location = var.location
  tags     = local.tags
}

# Central Log Analytics workspace for Container Apps telemetry.
resource "azurerm_log_analytics_workspace" "aep" {
  name                = "log-${var.name_prefix}-${var.environment}"
  location            = azurerm_resource_group.aep.location
  resource_group_name = azurerm_resource_group.aep.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.tags
}

module "network" {
  source              = "./modules/network"
  name_prefix         = var.name_prefix
  location            = var.location
  resource_group_name = azurerm_resource_group.aep.name
  vnet_address_space  = var.vnet_address_space
  subnet_prefixes     = var.subnet_prefixes
  tags                = local.tags
}

module "keyvault" {
  source              = "./modules/keyvault"
  name_prefix         = var.name_prefix
  location            = var.location
  resource_group_name = azurerm_resource_group.aep.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  pe_subnet_id        = module.network.subnet_ids["pe"]
  vnet_id             = module.network.vnet_id
  secrets             = var.kv_secrets
  admin_object_id     = data.azurerm_client_config.current.object_id
  tags                = local.tags
}

module "container_apps" {
  source                     = "./modules/container_apps"
  name_prefix                = var.name_prefix
  location                   = var.location
  resource_group_name        = azurerm_resource_group.aep.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.aep.id
  aca_subnet_id              = module.network.subnet_ids["aca"]
  acr_login_server           = data.azurerm_container_registry.acr.login_server
  acr_id                     = data.azurerm_container_registry.acr.id
  gateway_image              = var.gateway_image
  model_hub_image            = var.model_hub_image
  dashboard_image            = var.dashboard_image
  opa_image                  = var.opa_image
  economics_image            = var.economics_image
  action_item_engine_image   = var.action_item_engine_image
  control_plane_image        = var.control_plane_image
  scale                      = var.container_apps_scale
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

# Optional WAF in front of the dashboard. See modules/appgw's header comment
# for why this was repointed (VM IP -> dashboard Container App FQDN) rather
# than deleted or replaced with Front Door.
module "appgw" {
  source              = "./modules/appgw"
  count               = var.enable_app_gateway ? 1 : 0
  name_prefix         = var.name_prefix
  location            = var.location
  resource_group_name = azurerm_resource_group.aep.name
  subnet_id           = module.network.subnet_ids["appgw"]
  dns_label           = var.frontend_dns_label
  backend_fqdn        = module.container_apps.dashboard_hostname
  tags                = local.tags
}

module "cicd" {
  source           = "./modules/cicd"
  name_prefix      = var.name_prefix
  acr_id           = data.azurerm_container_registry.acr.id
  github_repo_url  = var.github_repo_url
  deploy_branch    = var.deploy_branch
  github_pat_token = var.github_pat_token
  tags             = local.tags
}
