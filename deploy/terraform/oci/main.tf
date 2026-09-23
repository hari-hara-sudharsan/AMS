###############################################################################
# AEP — OCI root module. Ports the Azure stack's topology: network core +
# Vault + Container Instances for ALL 8 services (gateway/opa/model-hub(aka
# compressor)/dashboard/economics/action-item-engine/control-plane), sharing
# one Load Balancer + WAF, plus a `cicd` module (OCI DevOps Build Pipelines)
# that builds+pushes 6 of those service images to OCIR from GitHub. See
# ../azure/README.md's ported-clouds table for the resource map.
#
# STATUS: not yet deployed anywhere, not validated (no terraform CLI was
# available to the environment that authored this). See ./README.md.
#
# REDESIGN NOTE (this session): the previous design ran a backend Compute
# instance (VM) that cloned the repo and used docker-compose to BUILD and run
# economics/action-item-engine/control-plane on-box, with a Function+API
# Gateway "deploy bridge" dispatching Instance Agent Commands to redeploy it
# on every push. Both the VM (`modules/vm_backend`) and its fronting
# Load Balancer/WAF (`modules/ingress`) are DELETED — there is no VM anywhere
# in this design now. All 8 services are pre-built container images run as
# OCI Container Instances, built by the new `cicd` module instead of on-box.
# The deploy-bridge Function (`deploy/functions/deploy-bridge-oci/`) existed
# solely to redeploy the VM and is deleted along with it — its "Terraform
# can't build Function images" gap is therefore moot, not fixed.
###############################################################################

locals {
  tags = merge(var.tags, { environment = var.environment })
  ad   = data.oci_identity_availability_domains.ads.availability_domains[0].name
}

module "network" {
  source           = "./modules/network"
  name_prefix      = var.name_prefix
  compartment_ocid = var.compartment_ocid
  vcn_cidr         = var.vcn_cidr
  subnet_cidrs     = var.subnet_cidrs
  tags             = local.tags
}

module "secrets" {
  source           = "./modules/secrets"
  name_prefix      = var.name_prefix
  compartment_ocid = var.compartment_ocid
  # The GitHub PAT is seeded here alongside var.app_secrets so the cicd
  # module's oci_devops_connection can reference it by Vault secret OCID
  # (its access_token argument requires a secret OCID, not a raw token —
  # confirmed against the OCI Terraform provider docs) rather than take the
  # raw PAT directly.
  secrets = merge(var.app_secrets, { "github-pat" = var.github_pat })
  tags    = local.tags
}

module "containers" {
  source                    = "./modules/containers"
  name_prefix               = var.name_prefix
  compartment_ocid          = var.compartment_ocid
  availability_domain       = local.ad
  subnet_id                 = module.network.subnet_ids["containers"]
  nsg_id                    = module.network.nsg_ids["containers"]
  ocir_repository_url       = var.ocir_repository_url
  ocir_pull_secret          = var.ocir_pull_secret
  gateway_image             = var.gateway_image
  model_hub_image           = var.model_hub_image
  dashboard_image           = var.dashboard_image
  opa_image                 = var.opa_image
  economics_image            = var.economics_image
  action_item_engine_image  = var.action_item_engine_image
  control_plane_image       = var.control_plane_image
  scale                     = var.containers_scale
  gateway_env               = var.gateway_env
  gateway_secrets           = var.gateway_secrets
  model_hub_env             = var.model_hub_env
  dashboard_secrets         = var.dashboard_secrets
  economics_env             = var.economics_env
  action_item_engine_env    = var.action_item_engine_env
  control_plane_env         = var.control_plane_env
  tags                      = local.tags
}

module "cicd" {
  source                    = "./modules/cicd"
  name_prefix               = var.name_prefix
  compartment_ocid          = var.compartment_ocid
  ocir_repository_url       = var.ocir_repository_url
  github_pat_secret_id      = module.secrets.secret_ids["github-pat"]
  deploy_branch             = var.deploy_branch
  economics_image           = var.economics_image
  action_item_engine_image  = var.action_item_engine_image
  control_plane_image       = var.control_plane_image
  model_hub_image           = var.model_hub_image
  dashboard_image           = var.dashboard_image
  gateway_image             = var.gateway_image
  tags                      = local.tags
}
