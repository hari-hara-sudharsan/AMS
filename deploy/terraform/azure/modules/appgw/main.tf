###############################################################################
# Application Gateway WAF_v2 + OWASP policy. Public HTTPS-to-backend WAF in
# front of the dashboard. LLM free-text arg names excluded from OWASP; JSON
# body inspection off (App GW can't field-exclude JSON bodies).
#
# NO-VM REDESIGN NOTE: this module used to front the backend VM's dashboard
# (:3000) by private IP. There is no VM anymore — every service, including the
# dashboard, is a Container App (see modules/container_apps). Container Apps'
# built-in ingress has no direct "attach an Azure WAF policy" knob the way App
# Gateway did, so the two idiomatic options were:
#   (a) front the dashboard with azurerm_cdn_frontdoor_profile + a Front Door
#       WAF policy (the modern replacement pattern for fronting non-VM/Container
#       Apps backends), or
#   (b) keep this existing, already-validated-on-paper App Gateway WAF_v2 and
#       just repoint its backend pool from the VM's IP to the dashboard
#       Container App's public HTTPS FQDN (by hostname, not IP).
# (b) was chosen: it changes the smallest surface area (one address-pool +
# backend-http-settings block) and reuses a shape that was already reviewed,
# vs. authoring an entirely new Front Door + WAF policy resource with no live
# environment available to validate it against. WAF coverage is therefore
# preserved, not dropped — see the root README's "WAF" section for the same
# reasoning written up for operators.
#
# Because the backend is now a Container Apps public FQDN (TLS-terminated,
# HTTPS-only, host-header-routed), the backend pool uses `fqdns` instead of
# `ip_addresses`, and http settings/probe both talk HTTPS:443 with
# `pick_host_name_from_backend_http_settings = true` so App Gateway sends the
# Host header the platform's ingress needs to route the request.
#
# NOTE: enable_app_gateway (root var) keeps this optional — the dashboard is
# also reachable directly via Container Apps ingress (module.container_apps
# output dashboard_fqdn) without this WAF layer in front of it.
###############################################################################

locals {
  gw_name = "agw-${var.name_prefix}"
}

resource "azurerm_public_ip" "agw" {
  name                = "pip-agw-${var.name_prefix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  allocation_method   = "Static"
  sku                 = "Standard"
  domain_name_label   = var.dns_label
  tags                = var.tags
}

resource "azurerm_web_application_firewall_policy" "waf" {
  name                = "wafpol-${var.name_prefix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags

  policy_settings {
    enabled                     = true
    mode                        = "Prevention"
    request_body_check          = false
    max_request_body_size_in_kb = 128
    file_upload_limit_in_mb     = 100
  }

  managed_rules {
    managed_rule_set {
      type    = "OWASP"
      version = "3.2"
    }

    dynamic "exclusion" {
      for_each = ["prompt", "priorOutputs", "messages", "content"]
      content {
        match_variable          = "RequestArgNames"
        selector                = exclusion.value
        selector_match_operator = "Equals"
      }
    }
  }
}

resource "azurerm_application_gateway" "agw" {
  name                = local.gw_name
  location            = var.location
  resource_group_name = var.resource_group_name
  firewall_policy_id  = azurerm_web_application_firewall_policy.waf.id
  tags                = var.tags

  sku {
    name     = "WAF_v2"
    tier     = "WAF_v2"
    capacity = 1
  }

  gateway_ip_configuration {
    name      = "appgw-ipcfg"
    subnet_id = var.subnet_id
  }

  frontend_port {
    name = "port80"
    port = 80
  }

  frontend_ip_configuration {
    name                 = "appgw-feip"
    public_ip_address_id = azurerm_public_ip.agw.id
  }

  backend_address_pool {
    name  = "dashboard-fqdn-pool"
    fqdns = [var.backend_fqdn]
  }

  probe {
    name                                      = "dashboard-probe"
    protocol                                  = "Https"
    path                                      = "/"
    interval                                  = 30
    timeout                                   = 30
    unhealthy_threshold                       = 3
    pick_host_name_from_backend_http_settings = true
    match {
      status_code = ["200-399"]
    }
  }

  backend_http_settings {
    name                                = "dashboard-https"
    port                                = 443
    protocol                            = "Https"
    cookie_based_affinity               = "Disabled"
    request_timeout                     = 120
    probe_name                          = "dashboard-probe"
    pick_host_name_from_backend_http_settings = true
  }

  http_listener {
    name                           = "http-listener"
    frontend_ip_configuration_name = "appgw-feip"
    frontend_port_name             = "port80"
    protocol                       = "Http"
  }

  request_routing_rule {
    name                       = "frontend-rule"
    rule_type                  = "Basic"
    priority                   = 100
    http_listener_name         = "http-listener"
    backend_address_pool_name  = "dashboard-fqdn-pool"
    backend_http_settings_name = "dashboard-https"
  }
}

output "frontend_url" {
  value = "http://${azurerm_public_ip.agw.fqdn}"
}

output "public_ip" {
  value = azurerm_public_ip.agw.ip_address
}
