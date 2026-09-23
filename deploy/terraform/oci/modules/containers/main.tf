###############################################################################
# Containers — OCI Container Instances, running ALL 8 AEP services (no VM
# anywhere in this design). Mirrors ../../azure/modules/container_apps, plus
# the 3 Python services (economics/action-item-engine/control-plane) that
# used to be built+run on a backend VM via docker-compose — they are now
# pre-built images (built by the sibling `cicd` module) run the exact same
# way as gateway/opa/model_hub always were here.
#
# THREE confirmed capability gaps vs. Azure Container Apps (see ./README.md):
#   1. No min/max autoscaling — var.scale is accepted for interface parity
#      only; exactly ONE instance per app is created regardless of its
#      values.
#   2. No secret-reference env injection (unlike AWS's valueFrom or GCP's
#      secret_key_ref) — gateway_secrets/dashboard_secrets/economics_env/
#      action_item_engine_env/control_plane_env are all injected as PLAIN
#      environment_variables, visible in Terraform state and the OCI
#      console, same caveat as the Azure port's own container-app "secret"
#      resource (which also stores raw values, just via a different API
#      shape). Do not treat this as more secure than it is.
#   3. No lightweight private-DNS service-discovery primitive as convenient
#      as AWS Cloud Map or a Cloud Run internal URL — internal-only services
#      (opa, economics, action_item_engine, control_plane) are wired to each
#      other and to gateway/dashboard by private VNIC IP, resolved at apply
#      time via Terraform resource references (e.g.
#      oci_container_instances_container_instance.economics.vnics[0].private_ip).
#
# gateway/model_hub/dashboard are fronted by ONE shared Load Balancer (3
# listeners on distinct ports, since path-based routing would break each
# app's root-path routing expectations), now also protected by an
# oci_waf_web_app_firewall (ported from the now-deleted modules/ingress,
# which used to front the VM instead — see ./README.md). opa, economics,
# action_item_engine, and control_plane are internal-only, reached via their
# private VNIC IPs directly — no LB backend, no DNS.
###############################################################################

locals {
  image_pull_secrets = var.ocir_pull_secret != "" ? [{
    secret_type       = "VAULT"
    registry_endpoint = split("/", var.ocir_repository_url)[0]
    secret_id         = var.ocir_pull_secret # expects a Vault secret OCID holding the docker auth config
  }] : []

  # Same key convention as the other 3 ports: lowercase-hyphenated secret keys
  # upper-case-underscore into the env var name.
  gateway_secrets_env   = { for k, v in var.gateway_secrets : upper(replace(k, "-", "_")) => v }
  dashboard_secrets_env = { for k, v in var.dashboard_secrets : upper(replace(k, "-", "_")) => v }
}

resource "oci_container_instances_container_instance" "gateway" {
  compartment_id       = var.compartment_ocid
  availability_domain  = var.availability_domain
  display_name         = "${var.name_prefix}-gateway"
  shape                = "CI.Standard.E4.Flex"
  freeform_tags        = var.tags

  shape_config {
    ocpus         = 1
    memory_in_gbs = 2
  }

  vnics {
    subnet_id        = var.subnet_id
    nsg_ids          = [var.nsg_id]
    is_public_ip_assigned = false
  }

  image_pull_secrets = local.image_pull_secrets

  containers {
    display_name = "gateway"
    image_url    = "${var.ocir_repository_url}/${var.gateway_image}"
    environment_variables = merge(var.gateway_env, local.gateway_secrets_env) # plain injection — see the capability-gap note above
  }
}

resource "oci_container_instances_container_instance" "opa" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "${var.name_prefix}-opa"
  shape               = "CI.Standard.E4.Flex"
  freeform_tags       = var.tags

  shape_config {
    ocpus         = 1
    memory_in_gbs = 1
  }

  vnics {
    subnet_id             = var.subnet_id
    nsg_ids               = [var.nsg_id]
    is_public_ip_assigned = false
  }

  containers {
    display_name = "opa"
    image_url    = var.opa_image
    command      = ["/opa", "run", "--server", "--addr=0.0.0.0:${var.opa_target_port}"]
  }
}

resource "oci_container_instances_container_instance" "model_hub" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "${var.name_prefix}-model-hub"
  shape               = "CI.Standard.E4.Flex"
  freeform_tags       = var.tags

  shape_config {
    ocpus         = 4
    memory_in_gbs = 8
  }

  vnics {
    subnet_id             = var.subnet_id
    nsg_ids               = [var.nsg_id]
    is_public_ip_assigned = false
  }

  image_pull_secrets = local.image_pull_secrets

  containers {
    display_name           = "model-hub"
    image_url               = "${var.ocir_repository_url}/${var.model_hub_image}"
    environment_variables   = var.model_hub_env
  }
}

# ── Economics (:8001) — internal-only, no LB backend, same pattern as opa ──
resource "oci_container_instances_container_instance" "economics" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "${var.name_prefix}-economics"
  shape               = "CI.Standard.E4.Flex"
  freeform_tags       = var.tags

  shape_config {
    ocpus         = 1
    memory_in_gbs = 2
  }

  vnics {
    subnet_id             = var.subnet_id
    nsg_ids               = [var.nsg_id]
    is_public_ip_assigned = false
  }

  image_pull_secrets = local.image_pull_secrets

  containers {
    display_name           = "economics"
    image_url               = "${var.ocir_repository_url}/${var.economics_image}"
    environment_variables   = var.economics_env # plain injection — see the capability-gap note above; no /health -> no LB health check needed since there's no LB backend for this instance
  }
}

# ── Action Item Engine (:8002) — internal-only, no LB backend. No /health
#    endpoint exists in this service — don't add one; there's no LB backend
#    here anyway so nothing would consume it.
resource "oci_container_instances_container_instance" "action_item_engine" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "${var.name_prefix}-action-item-engine"
  shape               = "CI.Standard.E4.Flex"
  freeform_tags       = var.tags

  shape_config {
    ocpus         = 1
    memory_in_gbs = 2
  }

  vnics {
    subnet_id             = var.subnet_id
    nsg_ids               = [var.nsg_id]
    is_public_ip_assigned = false
  }

  image_pull_secrets = local.image_pull_secrets

  containers {
    display_name = "action-item-engine"
    image_url    = "${var.ocir_repository_url}/${var.action_item_engine_image}"
    environment_variables = merge(
      var.action_item_engine_env,
      {
        # Wired automatically to the economics Container Instance's private
        # VNIC IP — replaces the old http://${var.vm_private_ip}:8001 pattern.
        ECONOMICS_SERVICE_URL = "http://${oci_container_instances_container_instance.economics.vnics[0].private_ip}:${var.economics_target_port}"
      },
    ) # plain injection — see the capability-gap note above
  }
}

# ── Control Plane (:8003) — internal-only, no LB backend. Its Dockerfile CMD
#    already runs `alembic upgrade head` before uvicorn at container startup.
resource "oci_container_instances_container_instance" "control_plane" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "${var.name_prefix}-control-plane"
  shape               = "CI.Standard.E4.Flex"
  freeform_tags       = var.tags

  shape_config {
    ocpus         = 1
    memory_in_gbs = 2
  }

  vnics {
    subnet_id             = var.subnet_id
    nsg_ids               = [var.nsg_id]
    is_public_ip_assigned = false
  }

  image_pull_secrets = local.image_pull_secrets

  containers {
    display_name           = "control-plane"
    image_url               = "${var.ocir_repository_url}/${var.control_plane_image}"
    environment_variables   = var.control_plane_env # plain injection — see the capability-gap note above
  }
}

resource "oci_container_instances_container_instance" "dashboard" {
  compartment_id      = var.compartment_ocid
  availability_domain = var.availability_domain
  display_name        = "${var.name_prefix}-dashboard"
  shape               = "CI.Standard.E4.Flex"
  freeform_tags       = var.tags

  shape_config {
    ocpus         = 1
    memory_in_gbs = 2
  }

  vnics {
    subnet_id             = var.subnet_id
    nsg_ids               = [var.nsg_id]
    is_public_ip_assigned = false
  }

  image_pull_secrets = local.image_pull_secrets

  containers {
    display_name = "dashboard"
    image_url    = "${var.ocir_repository_url}/${var.dashboard_image}"
    environment_variables = merge(
      {
        LITELLM_URL            = "http://${oci_container_instances_container_instance.gateway.vnics[0].private_ip}:${var.gateway_target_port}"
        AEP_GATEWAY_URL        = "http://${oci_container_instances_container_instance.gateway.vnics[0].private_ip}:${var.gateway_target_port}"
        ECONOMICS_SERVICE_URL  = "http://${oci_container_instances_container_instance.economics.vnics[0].private_ip}:${var.economics_target_port}"
        AIE_SERVICE_URL        = "http://${oci_container_instances_container_instance.action_item_engine.vnics[0].private_ip}:${var.action_item_engine_target_port}"
        ACTION_ITEM_ENGINE_URL = "http://${oci_container_instances_container_instance.action_item_engine.vnics[0].private_ip}:${var.action_item_engine_target_port}"
        CONTROL_PLANE_URL      = "http://${oci_container_instances_container_instance.control_plane.vnics[0].private_ip}:${var.control_plane_target_port}"
        COMPRESSOR_URL         = "http://${oci_container_instances_container_instance.model_hub.vnics[0].private_ip}:${var.model_hub_target_port}/models/llmlingua2"
        NEURO_USERS_TABLE      = "app_user"
        OPA_URL                = "http://${oci_container_instances_container_instance.opa.vnics[0].private_ip}:${var.opa_target_port}"
      },
      local.dashboard_secrets_env, # plain injection — see the capability-gap note above
    )
  }
}

# ── Shared Load Balancer (3 listeners, one per externally-reachable app) ───
resource "oci_load_balancer_load_balancer" "containers" {
  compartment_id             = var.compartment_ocid
  display_name               = "lb-${var.name_prefix}-containers"
  shape                      = "flexible"
  subnet_ids                 = [var.subnet_id]
  network_security_group_ids = [var.nsg_id]
  is_private                 = false
  freeform_tags               = var.tags

  shape_details {
    minimum_bandwidth_in_mbps = 10
    maximum_bandwidth_in_mbps = 100
  }
}

resource "oci_load_balancer_backend_set" "gateway" {
  name             = "bes-${var.name_prefix}-gateway"
  load_balancer_id = oci_load_balancer_load_balancer.containers.id
  policy           = "ROUND_ROBIN"
  health_checker {
    protocol = "HTTP"
    port     = var.gateway_target_port
    url_path = "/health"
  }
}
resource "oci_load_balancer_backend" "gateway" {
  load_balancer_id = oci_load_balancer_load_balancer.containers.id
  backendset_name  = oci_load_balancer_backend_set.gateway.name
  ip_address       = oci_container_instances_container_instance.gateway.vnics[0].private_ip
  port             = var.gateway_target_port
}
resource "oci_load_balancer_listener" "gateway" {
  load_balancer_id         = oci_load_balancer_load_balancer.containers.id
  name                     = "listener-${var.name_prefix}-gateway"
  default_backend_set_name = oci_load_balancer_backend_set.gateway.name
  port                     = 8080
  protocol                 = "HTTP"
}

resource "oci_load_balancer_backend_set" "model_hub" {
  name             = "bes-${var.name_prefix}-model-hub"
  load_balancer_id = oci_load_balancer_load_balancer.containers.id
  policy           = "ROUND_ROBIN"
  health_checker {
    protocol = "HTTP"
    port     = var.model_hub_target_port
    url_path = "/"
  }
}
resource "oci_load_balancer_backend" "model_hub" {
  load_balancer_id = oci_load_balancer_load_balancer.containers.id
  backendset_name  = oci_load_balancer_backend_set.model_hub.name
  ip_address       = oci_container_instances_container_instance.model_hub.vnics[0].private_ip
  port             = var.model_hub_target_port
}
resource "oci_load_balancer_listener" "model_hub" {
  load_balancer_id         = oci_load_balancer_load_balancer.containers.id
  name                     = "listener-${var.name_prefix}-model-hub"
  default_backend_set_name = oci_load_balancer_backend_set.model_hub.name
  port                     = 8081
  protocol                 = "HTTP"
}

resource "oci_load_balancer_backend_set" "dashboard" {
  name             = "bes-${var.name_prefix}-dashboard"
  load_balancer_id = oci_load_balancer_load_balancer.containers.id
  policy           = "ROUND_ROBIN"
  health_checker {
    protocol = "HTTP"
    port     = var.dashboard_target_port
    url_path = "/"
  }
}
resource "oci_load_balancer_backend" "dashboard" {
  load_balancer_id = oci_load_balancer_load_balancer.containers.id
  backendset_name  = oci_load_balancer_backend_set.dashboard.name
  ip_address       = oci_container_instances_container_instance.dashboard.vnics[0].private_ip
  port             = var.dashboard_target_port
}
resource "oci_load_balancer_listener" "dashboard" {
  load_balancer_id         = oci_load_balancer_load_balancer.containers.id
  name                     = "listener-${var.name_prefix}-dashboard"
  default_backend_set_name = oci_load_balancer_backend_set.dashboard.name
  port                     = 80
  protocol                 = "HTTP"
}

# ── WAF, now fronting THIS shared containers Load Balancer instead of the
#    (deleted) VM-fronting one in the old modules/ingress. Ported verbatim
#    from that module's resource shapes — same unverified-schema caveat
#    applies (see ./README.md's known gaps): the exact required
#    request_protection/rule-set configuration was not validated against a
#    live policy.
resource "oci_waf_web_app_firewall_policy" "containers" {
  compartment_id = var.compartment_ocid
  display_name   = "wafpolicy-${var.name_prefix}-containers"
  freeform_tags  = var.tags

  request_protection {
    body_inspection_size_limit_in_bytes = 8192
  }
}

resource "oci_waf_web_app_firewall" "containers" {
  compartment_id             = var.compartment_ocid
  display_name               = "waf-${var.name_prefix}-containers"
  backend_type               = "LOAD_BALANCER"
  load_balancer_id           = oci_load_balancer_load_balancer.containers.id
  web_app_firewall_policy_id = oci_waf_web_app_firewall_policy.containers.id
  freeform_tags               = var.tags
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "gateway_fqdn" {
  value = "http://${oci_load_balancer_load_balancer.containers.ip_address_details[0].ip_address}:8080"
}
output "model_hub_fqdn" {
  value = "http://${oci_load_balancer_load_balancer.containers.ip_address_details[0].ip_address}:8081"
}
output "dashboard_fqdn" {
  value = "http://${oci_load_balancer_load_balancer.containers.ip_address_details[0].ip_address}"
}
output "opa_internal_url" {
  value = "http://${oci_container_instances_container_instance.opa.vnics[0].private_ip}:${var.opa_target_port}"
}
output "economics_internal_url" {
  value = "http://${oci_container_instances_container_instance.economics.vnics[0].private_ip}:${var.economics_target_port}"
}
output "action_item_engine_internal_url" {
  value = "http://${oci_container_instances_container_instance.action_item_engine.vnics[0].private_ip}:${var.action_item_engine_target_port}"
}
output "control_plane_internal_url" {
  value = "http://${oci_container_instances_container_instance.control_plane.vnics[0].private_ip}:${var.control_plane_target_port}"
}
