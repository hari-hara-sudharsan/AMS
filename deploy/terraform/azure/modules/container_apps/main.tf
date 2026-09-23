###############################################################################
# Container Apps — fully-containerized layer. ALL 8 services run here now;
# there is no backend VM (see root main.tf comment / README "no-VM redesign").
#
#   aep-aca-env      VNet-integrated (snet-aca)  -> dashboard, economics,
#                                                    action-item-engine,
#                                                    control-plane
#   aep-gateway-env  non-VNet                    -> gateway, opa, model-hub
#
# economics / action_item_engine / control_plane are internal-only apps
# (ingress.external_enabled = false), following the exact same pattern already
# used for `azurerm_container_app.opa` below — reached by other apps in the
# SAME Container Apps environment via their internal FQDN
# (`<app>.internal.<env-id>.<region>.azurecontainerapps.io`). They are placed
# in the `aca` (VNet) environment, the SAME one dashboard uses, specifically
# so dashboard's ECONOMICS_SERVICE_URL / AIE_SERVICE_URL / CONTROL_PLANE_URL
# actually resolve — Container Apps' internal-ingress FQDNs only resolve for
# callers within the same environment, and an earlier pass placed these three
# in the `gateway` env instead, which silently broke that (documented, then
# fixed, in this pass). `opa` stays in the `gateway` env since only `gateway`
# itself calls it internally there; nothing in `aca` needs to reach `opa`.
#
# Images in ACR are pulled with a shared user-assigned identity (AcrPull),
# created + role-assigned BEFORE the apps to avoid the first-pull chicken-egg.
###############################################################################

locals {
  cpu_mem = {
    gateway            = { cpu = 0.5, memory = "1Gi" }
    dashboard          = { cpu = 0.5, memory = "1Gi" }
    model_hub          = { cpu = 4.0, memory = "8Gi" }
    opa                = { cpu = 0.25, memory = "0.5Gi" }
    economics          = { cpu = 0.5, memory = "1Gi" }
    action_item_engine = { cpu = 0.5, memory = "1Gi" }
    control_plane      = { cpu = 0.5, memory = "1Gi" }
  }

  gateway_fqdn            = azurerm_container_app.gateway.ingress[0].fqdn
  model_hub_fqdn          = azurerm_container_app.model_hub.ingress[0].fqdn
  economics_fqdn          = azurerm_container_app.economics.ingress[0].fqdn
  action_item_engine_fqdn = azurerm_container_app.action_item_engine.ingress[0].fqdn
  control_plane_fqdn      = azurerm_container_app.control_plane.ingress[0].fqdn

  # Dashboard BFF wiring (non-secret). economics/action_item_engine/
  # control_plane are internal Container Apps in the SAME "aca" env as
  # dashboard itself, so these internal FQDNs actually resolve; gateway/
  # model-hub live in the separate "gateway" env and are external HTTPS.
  dashboard_plain_env = {
    LITELLM_URL            = "https://${local.gateway_fqdn}"
    AEP_GATEWAY_URL        = "https://${local.gateway_fqdn}"
    ECONOMICS_SERVICE_URL  = "http://${local.economics_fqdn}"
    AIE_SERVICE_URL        = "http://${local.action_item_engine_fqdn}"
    ACTION_ITEM_ENGINE_URL = "http://${local.action_item_engine_fqdn}"
    CONTROL_PLANE_URL      = "http://${local.control_plane_fqdn}"
    COMPRESSOR_URL         = "https://${local.model_hub_fqdn}/models/llmlingua2"
    NEURO_USERS_TABLE      = "app_user"
  }

  # Secret-backed dashboard env — wired only when the secret is supplied.
  dashboard_secret_env = {
    NEURO_DATABASE_URL  = "neuro-database-url"
    AUTH_SESSION_SECRET = "auth-session-secret"
  }
  dashboard_secret_env_present = {
    for env_name, secret_name in local.dashboard_secret_env :
    env_name => secret_name if contains(nonsensitive(toset(keys(var.dashboard_secrets))), secret_name)
  }

  # action_item_engine's ECONOMICS_SERVICE_URL + LITELLM_URL are auto-derived
  # from the sibling apps' own FQDNs (same convention as dashboard_plain_env
  # above), merged with any operator-supplied plain env.
  action_item_engine_plain_env = merge(var.action_item_engine_env, {
    ECONOMICS_SERVICE_URL = "http://${local.economics_fqdn}"
    LITELLM_URL           = "https://${local.gateway_fqdn}"
  })

  # control_plane's LITELLM_URL is likewise auto-derived; RUN_MIGRATIONS_ON_STARTUP
  # etc. come from the operator-supplied control_plane_env.
  control_plane_plain_env = merge(var.control_plane_env, {
    LITELLM_URL = "https://${local.gateway_fqdn}"
  })
}

# ── Shared pull identity + AcrPull ──────────────────────────────────────────
resource "azurerm_user_assigned_identity" "aca_pull" {
  name                = "${var.name_prefix}-aca-pull"
  location            = var.location
  resource_group_name = var.resource_group_name
  tags                = var.tags
}

resource "azurerm_role_assignment" "aca_acr_pull" {
  scope                = var.acr_id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.aca_pull.principal_id
}

# ── Environments ────────────────────────────────────────────────────────────
resource "azurerm_container_app_environment" "aca" {
  name                       = "${var.name_prefix}-aca-env"
  location                   = var.location
  resource_group_name        = var.resource_group_name
  log_analytics_workspace_id = var.log_analytics_workspace_id

  infrastructure_subnet_id       = var.aca_subnet_id
  internal_load_balancer_enabled = false
  tags                           = var.tags
}

resource "azurerm_container_app_environment" "gateway" {
  name                       = "${var.name_prefix}-gateway-env"
  location                   = var.location
  resource_group_name        = var.resource_group_name
  log_analytics_workspace_id = var.log_analytics_workspace_id
  tags                       = var.tags
}

# ── Gateway (LiteLLM proxy) — external HTTPS ────────────────────────────────
resource "azurerm_container_app" "gateway" {
  name                         = "${var.name_prefix}-gateway"
  container_app_environment_id = azurerm_container_app_environment.gateway.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_pull.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.aca_pull.id
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.gateway_secrets)))
    content {
      name  = secret.value
      value = var.gateway_secrets[secret.value]
    }
  }

  template {
    min_replicas = var.scale["gateway"].min
    max_replicas = var.scale["gateway"].max

    container {
      name   = "gateway"
      image  = "${var.acr_login_server}/${var.gateway_image}"
      cpu    = local.cpu_mem.gateway.cpu
      memory = local.cpu_mem.gateway.memory

      dynamic "env" {
        for_each = var.gateway_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = nonsensitive(toset(keys(var.gateway_secrets)))
        content {
          name        = replace(upper(env.value), "-", "_")
          secret_name = env.value
        }
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = var.gateway_target_port
    transport        = "auto"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.aca_acr_pull]
}

# ── OPA (policy engine) — internal only, public image ───────────────────────
resource "azurerm_container_app" "opa" {
  name                         = "${var.name_prefix}-opa"
  container_app_environment_id = azurerm_container_app_environment.gateway.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  template {
    min_replicas = var.scale["opa"].min
    max_replicas = var.scale["opa"].max

    container {
      name    = "opa"
      image   = var.opa_image
      cpu     = local.cpu_mem.opa.cpu
      memory  = local.cpu_mem.opa.memory
      command = ["/opa", "run", "--server", "--addr=0.0.0.0:${var.opa_target_port}"]
    }
  }

  ingress {
    external_enabled = false
    target_port      = var.opa_target_port
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }
}

# ── Model hub / compressor (LLMLingua-2 + DeBERTa) — external HTTPS ─────────
resource "azurerm_container_app" "model_hub" {
  name                         = "${var.name_prefix}-model-hub"
  container_app_environment_id = azurerm_container_app_environment.gateway.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_pull.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.aca_pull.id
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.model_hub_secrets)))
    content {
      name  = secret.value
      value = var.model_hub_secrets[secret.value]
    }
  }

  template {
    min_replicas = var.scale["model_hub"].min
    max_replicas = var.scale["model_hub"].max

    container {
      name   = "model-hub"
      image  = "${var.acr_login_server}/${var.model_hub_image}"
      cpu    = local.cpu_mem.model_hub.cpu
      memory = local.cpu_mem.model_hub.memory

      dynamic "env" {
        for_each = var.model_hub_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = nonsensitive(toset(keys(var.model_hub_secrets)))
        content {
          name        = replace(upper(env.value), "-", "_")
          secret_name = env.value
        }
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = var.model_hub_target_port
    transport        = "auto"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.aca_acr_pull]
}

# ── economics (:8001) — internal only, health check GET /health ────────────
resource "azurerm_container_app" "economics" {
  name                         = "${var.name_prefix}-economics"
  container_app_environment_id = azurerm_container_app_environment.aca.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_pull.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.aca_pull.id
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.economics_secrets)))
    content {
      name  = secret.value
      value = var.economics_secrets[secret.value]
    }
  }

  template {
    min_replicas = var.scale["economics"].min
    max_replicas = var.scale["economics"].max

    container {
      name   = "economics"
      image  = "${var.acr_login_server}/${var.economics_image}"
      cpu    = local.cpu_mem.economics.cpu
      memory = local.cpu_mem.economics.memory

      dynamic "env" {
        for_each = var.economics_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = nonsensitive(toset(keys(var.economics_secrets)))
        content {
          name        = replace(upper(env.value), "-", "_")
          secret_name = env.value
        }
      }
    }
  }

  ingress {
    external_enabled = false
    target_port      = var.economics_target_port
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.aca_acr_pull]
}

# ── action_item_engine (:8002) — internal only. NO /health endpoint exists;
# Container Apps' default TCP startup check is used instead of an HTTP probe.
# AsyncIOScheduler requires exactly ONE running instance (see scale default
# {min=1,max=1} in root variables.tf) — do not scale this app out.
resource "azurerm_container_app" "action_item_engine" {
  name                         = "${var.name_prefix}-action-item-engine"
  container_app_environment_id = azurerm_container_app_environment.aca.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_pull.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.aca_pull.id
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.action_item_engine_secrets)))
    content {
      name  = secret.value
      value = var.action_item_engine_secrets[secret.value]
    }
  }

  template {
    min_replicas = var.scale["action_item_engine"].min
    max_replicas = var.scale["action_item_engine"].max

    container {
      name   = "action-item-engine"
      image  = "${var.acr_login_server}/${var.action_item_engine_image}"
      cpu    = local.cpu_mem.action_item_engine.cpu
      memory = local.cpu_mem.action_item_engine.memory

      dynamic "env" {
        for_each = local.action_item_engine_plain_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = nonsensitive(toset(keys(var.action_item_engine_secrets)))
        content {
          name        = replace(upper(env.value), "-", "_")
          secret_name = env.value
        }
      }
    }
  }

  ingress {
    external_enabled = false
    target_port      = var.action_item_engine_target_port
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.aca_acr_pull]
}

# ── control_plane (:8003) — internal only, health check GET /health. Runs
# `alembic upgrade head` at container startup (baked into its Dockerfile CMD)
# when RUN_MIGRATIONS_ON_STARTUP is set true via control_plane_env.
resource "azurerm_container_app" "control_plane" {
  name                         = "${var.name_prefix}-control-plane"
  container_app_environment_id = azurerm_container_app_environment.aca.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_pull.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.aca_pull.id
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.control_plane_secrets)))
    content {
      name  = secret.value
      value = var.control_plane_secrets[secret.value]
    }
  }

  template {
    min_replicas = var.scale["control_plane"].min
    max_replicas = var.scale["control_plane"].max

    container {
      name   = "control-plane"
      image  = "${var.acr_login_server}/${var.control_plane_image}"
      cpu    = local.cpu_mem.control_plane.cpu
      memory = local.cpu_mem.control_plane.memory

      dynamic "env" {
        for_each = local.control_plane_plain_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = nonsensitive(toset(keys(var.control_plane_secrets)))
        content {
          name        = replace(upper(env.value), "-", "_")
          secret_name = env.value
        }
      }
    }
  }

  ingress {
    external_enabled = false
    target_port      = var.control_plane_target_port
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.aca_acr_pull]
}

# ── Dashboard (Next.js) — external HTTPS, VNet env ──────────────────────────
resource "azurerm_container_app" "dashboard" {
  name                         = "${var.name_prefix}-dashboard"
  container_app_environment_id = azurerm_container_app_environment.aca.id
  resource_group_name          = var.resource_group_name
  revision_mode                = "Single"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.aca_pull.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.aca_pull.id
  }

  dynamic "secret" {
    for_each = nonsensitive(toset(keys(var.dashboard_secrets)))
    content {
      name  = secret.value
      value = var.dashboard_secrets[secret.value]
    }
  }

  template {
    min_replicas = var.scale["dashboard"].min
    max_replicas = var.scale["dashboard"].max

    container {
      name   = "dashboard"
      image  = "${var.acr_login_server}/${var.dashboard_image}"
      cpu    = local.cpu_mem.dashboard.cpu
      memory = local.cpu_mem.dashboard.memory

      dynamic "env" {
        for_each = local.dashboard_plain_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.dashboard_secret_env_present
        content {
          name        = env.key
          secret_name = env.value
        }
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = var.dashboard_target_port
    transport        = "auto"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [azurerm_role_assignment.aca_acr_pull]
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "gateway_fqdn" {
  value = "https://${azurerm_container_app.gateway.ingress[0].fqdn}"
}

output "model_hub_fqdn" {
  value = "https://${azurerm_container_app.model_hub.ingress[0].fqdn}"
}

output "dashboard_fqdn" {
  value = "https://${azurerm_container_app.dashboard.ingress[0].fqdn}"
}

# Raw hostname (no scheme) — used by the appgw module's FQDN-based backend pool.
output "dashboard_hostname" {
  value = azurerm_container_app.dashboard.ingress[0].fqdn
}

# Internal-only FQDNs. Not reachable from outside the "aca" environment they
# share with dashboard — exposed as outputs for visibility/debugging, not for
# external consumption.
output "economics_internal_fqdn" {
  value = azurerm_container_app.economics.ingress[0].fqdn
}

output "action_item_engine_internal_fqdn" {
  value = azurerm_container_app.action_item_engine.ingress[0].fqdn
}

output "control_plane_internal_fqdn" {
  value = azurerm_container_app.control_plane.ingress[0].fqdn
}
