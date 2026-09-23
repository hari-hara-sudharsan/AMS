###############################################################################
# Containers — Cloud Run v2, ALL 8 AEP services (no VM in this design — see
# ../../README.md). Mirrors ../../azure/modules/container_apps in spirit;
# gateway/model_hub/dashboard get public ingress + a run.invoker binding for
# allUsers (Cloud Run requires that IAM binding even with ingress=all).
# opa/economics/action_item_engine/control_plane are internal-only
# (INGRESS_TRAFFIC_INTERNAL_ONLY, no invoker binding) — reached by other
# services via their Cloud Run URI (e.g. google_cloud_run_v2_service.economics.uri),
# same pattern as the pre-existing opa_internal_url output.
#
# *_secrets maps are written to Secret Manager and injected via Cloud Run's
# secret_key_ref, never as plaintext env vars. Images are built/pushed by
# ../cicd (Cloud Build) — this module only runs whatever tag is currently
# named by *_image.
###############################################################################

locals {
  cpu_mem = {
    gateway             = { cpu = "1", memory = "1Gi" }
    dashboard           = { cpu = "1", memory = "1Gi" }
    model_hub           = { cpu = "4", memory = "8Gi" }
    opa                 = { cpu = "1", memory = "512Mi" }
    economics           = { cpu = "1", memory = "1Gi" }
    action_item_engine  = { cpu = "1", memory = "512Mi" }
    control_plane       = { cpu = "1", memory = "512Mi" }
  }

  gateway_fqdn   = trimprefix(google_cloud_run_v2_service.gateway.uri, "https://")
  model_hub_fqdn = trimprefix(google_cloud_run_v2_service.model_hub.uri, "https://")

  dashboard_plain_env = {
    LITELLM_URL            = google_cloud_run_v2_service.gateway.uri
    AEP_GATEWAY_URL        = google_cloud_run_v2_service.gateway.uri
    ECONOMICS_SERVICE_URL  = google_cloud_run_v2_service.economics.uri
    AIE_SERVICE_URL        = google_cloud_run_v2_service.action_item_engine.uri
    ACTION_ITEM_ENGINE_URL = google_cloud_run_v2_service.action_item_engine.uri
    CONTROL_PLANE_URL      = google_cloud_run_v2_service.control_plane.uri
    COMPRESSOR_URL         = "${google_cloud_run_v2_service.model_hub.uri}/models/llmlingua2"
    NEURO_USERS_TABLE      = "app_user"
    OPA_URL                = google_cloud_run_v2_service.opa.uri
  }

  # action_item_engine's only computed plain envs; user-supplied
  # var.action_item_engine_env is merged in underneath (computed values win).
  action_item_engine_plain_env = merge(var.action_item_engine_env, {
    ECONOMICS_SERVICE_URL = google_cloud_run_v2_service.economics.uri
    LITELLM_URL            = google_cloud_run_v2_service.gateway.uri
  })

  # control_plane's only computed plain env; user-supplied var.control_plane_env
  # (e.g. RUN_MIGRATIONS_ON_STARTUP) is merged in underneath.
  control_plane_plain_env = merge(var.control_plane_env, {
    LITELLM_URL = google_cloud_run_v2_service.gateway.uri
  })
}

resource "google_vpc_access_connector" "main" {
  name = "vpc-conn-${var.name_prefix}"
  subnet {
    name = var.containers_subnet_name
  }
  min_instances = 2
  max_instances = 3
}

# ── Service accounts (one per app, least-privilege AR pull) ────────────────
resource "google_service_account" "gateway" {
  account_id   = "${var.name_prefix}-run-gateway"
  display_name = "AEP Cloud Run — gateway"
}
resource "google_service_account" "model_hub" {
  account_id   = "${var.name_prefix}-run-model-hub"
  display_name = "AEP Cloud Run — model-hub"
}
resource "google_service_account" "dashboard" {
  account_id   = "${var.name_prefix}-run-dashboard"
  display_name = "AEP Cloud Run — dashboard"
}
resource "google_service_account" "economics" {
  account_id   = "${var.name_prefix}-run-economics"
  display_name = "AEP Cloud Run — economics"
}
resource "google_service_account" "action_item_engine" {
  account_id   = "${var.name_prefix}-run-aie"
  display_name = "AEP Cloud Run — action-item-engine"
}
resource "google_service_account" "control_plane" {
  account_id   = "${var.name_prefix}-run-control-plane"
  display_name = "AEP Cloud Run — control-plane"
}

resource "google_project_iam_member" "ar_reader" {
  for_each = {
    gateway            = google_service_account.gateway.email
    model_hub          = google_service_account.model_hub.email
    dashboard          = google_service_account.dashboard.email
    economics          = google_service_account.economics.email
    action_item_engine = google_service_account.action_item_engine.email
    control_plane      = google_service_account.control_plane.email
  }
  project = var.project_id
  role    = "roles/artifactregistry.reader"
  member  = "serviceAccount:${each.value}"
}

# ── Secret Manager entries for container-injected secrets ─────────────────
resource "google_secret_manager_secret" "gateway" {
  for_each  = nonsensitive(toset([for k, v in var.gateway_secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-gateway-${each.key}"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "gateway" {
  for_each    = nonsensitive(toset([for k, v in var.gateway_secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.gateway[each.key].id
  secret_data = var.gateway_secrets[each.key]
}
resource "google_secret_manager_secret_iam_member" "gateway" {
  for_each  = nonsensitive(toset([for k, v in var.gateway_secrets : k if trimspace(v) != ""]))
  secret_id = google_secret_manager_secret.gateway[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.gateway.email}"
}

resource "google_secret_manager_secret" "dashboard" {
  for_each  = nonsensitive(toset([for k, v in var.dashboard_secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-dashboard-${each.key}"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "dashboard" {
  for_each    = nonsensitive(toset([for k, v in var.dashboard_secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.dashboard[each.key].id
  secret_data = var.dashboard_secrets[each.key]
}
resource "google_secret_manager_secret_iam_member" "dashboard" {
  for_each  = nonsensitive(toset([for k, v in var.dashboard_secrets : k if trimspace(v) != ""]))
  secret_id = google_secret_manager_secret.dashboard[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.dashboard.email}"
}

resource "google_secret_manager_secret" "model_hub" {
  for_each  = nonsensitive(toset([for k, v in var.model_hub_secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-model-hub-${each.key}"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "model_hub" {
  for_each    = nonsensitive(toset([for k, v in var.model_hub_secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.model_hub[each.key].id
  secret_data = var.model_hub_secrets[each.key]
}
resource "google_secret_manager_secret_iam_member" "model_hub" {
  for_each  = nonsensitive(toset([for k, v in var.model_hub_secrets : k if trimspace(v) != ""]))
  secret_id = google_secret_manager_secret.model_hub[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.model_hub.email}"
}

resource "google_secret_manager_secret" "economics" {
  for_each  = nonsensitive(toset([for k, v in var.economics_secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-economics-${each.key}"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "economics" {
  for_each    = nonsensitive(toset([for k, v in var.economics_secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.economics[each.key].id
  secret_data = var.economics_secrets[each.key]
}
resource "google_secret_manager_secret_iam_member" "economics" {
  for_each  = nonsensitive(toset([for k, v in var.economics_secrets : k if trimspace(v) != ""]))
  secret_id = google_secret_manager_secret.economics[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.economics.email}"
}

resource "google_secret_manager_secret" "action_item_engine" {
  for_each  = nonsensitive(toset([for k, v in var.action_item_engine_secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-aie-${each.key}"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "action_item_engine" {
  for_each    = nonsensitive(toset([for k, v in var.action_item_engine_secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.action_item_engine[each.key].id
  secret_data = var.action_item_engine_secrets[each.key]
}
resource "google_secret_manager_secret_iam_member" "action_item_engine" {
  for_each  = nonsensitive(toset([for k, v in var.action_item_engine_secrets : k if trimspace(v) != ""]))
  secret_id = google_secret_manager_secret.action_item_engine[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.action_item_engine.email}"
}

resource "google_secret_manager_secret" "control_plane" {
  for_each  = nonsensitive(toset([for k, v in var.control_plane_secrets : k if trimspace(v) != ""]))
  secret_id = "${var.name_prefix}-control-plane-${each.key}"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "control_plane" {
  for_each    = nonsensitive(toset([for k, v in var.control_plane_secrets : k if trimspace(v) != ""]))
  secret      = google_secret_manager_secret.control_plane[each.key].id
  secret_data = var.control_plane_secrets[each.key]
}
resource "google_secret_manager_secret_iam_member" "control_plane" {
  for_each  = nonsensitive(toset([for k, v in var.control_plane_secrets : k if trimspace(v) != ""]))
  secret_id = google_secret_manager_secret.control_plane[each.key].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.control_plane.email}"
}

# ── Cloud Run services ──────────────────────────────────────────────────────
resource "google_cloud_run_v2_service" "gateway" {
  name     = "${var.name_prefix}-gateway"
  location = var.region
  labels   = var.tags
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.gateway.email
    scaling {
      min_instance_count = var.scale["gateway"].min
      max_instance_count = var.scale["gateway"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${var.artifact_registry_url}/${var.gateway_image}"
      ports {
        container_port = var.gateway_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.gateway.cpu
          memory = local.cpu_mem.gateway.memory
        }
      }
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
          name = replace(upper(env.value), "-", "_")
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.gateway[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "gateway_public" {
  name     = google_cloud_run_v2_service.gateway.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service" "opa" {
  name     = "${var.name_prefix}-opa"
  location = var.region
  labels   = var.tags
  ingress  = "INGRESS_TRAFFIC_INTERNAL_ONLY"

  template {
    scaling {
      min_instance_count = var.scale["opa"].min
      max_instance_count = var.scale["opa"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image   = var.opa_image
      command = ["/opa", "run", "--server", "--addr=0.0.0.0:${var.opa_target_port}"]
      ports {
        container_port = var.opa_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.opa.cpu
          memory = local.cpu_mem.opa.memory
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service" "model_hub" {
  name     = "${var.name_prefix}-model-hub"
  location = var.region
  labels   = var.tags
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.model_hub.email
    scaling {
      min_instance_count = var.scale["model_hub"].min
      max_instance_count = var.scale["model_hub"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${var.artifact_registry_url}/${var.model_hub_image}"
      ports {
        container_port = var.model_hub_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.model_hub.cpu
          memory = local.cpu_mem.model_hub.memory
        }
      }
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
          name = replace(upper(env.value), "-", "_")
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.model_hub[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "model_hub_public" {
  name     = google_cloud_run_v2_service.model_hub.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_cloud_run_v2_service" "dashboard" {
  name     = "${var.name_prefix}-dashboard"
  location = var.region
  labels   = var.tags
  # INTERNAL_LOAD_BALANCING (not ALL) so the Cloud Armor-fronted serverless
  # NEG + LB in ./cloud_armor.tf is the sole external path in — Google's LB
  # traffic is treated as "internal" for this ingress setting even though
  # end users reach it externally. See ./cloud_armor.tf's header comment.
  ingress = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCING"

  template {
    service_account = google_service_account.dashboard.email
    scaling {
      min_instance_count = var.scale["dashboard"].min
      max_instance_count = var.scale["dashboard"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${var.artifact_registry_url}/${var.dashboard_image}"
      ports {
        container_port = var.dashboard_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.dashboard.cpu
          memory = local.cpu_mem.dashboard.memory
        }
      }
      dynamic "env" {
        for_each = local.dashboard_plain_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = nonsensitive(toset(keys(var.dashboard_secrets)))
        content {
          name = upper(replace(env.value, "-", "_"))
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.dashboard[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

resource "google_cloud_run_v2_service_iam_member" "dashboard_public" {
  name     = google_cloud_run_v2_service.dashboard.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# ── economics (:8001) — internal-only, mirrors opa exactly ─────────────────
resource "google_cloud_run_v2_service" "economics" {
  name     = "${var.name_prefix}-economics"
  location = var.region
  labels   = var.tags
  ingress  = "INGRESS_TRAFFIC_INTERNAL_ONLY"

  template {
    service_account = google_service_account.economics.email
    scaling {
      min_instance_count = var.scale["economics"].min
      max_instance_count = var.scale["economics"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${var.artifact_registry_url}/${var.economics_image}"
      ports {
        container_port = var.economics_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.economics.cpu
          memory = local.cpu_mem.economics.memory
        }
      }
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
          name = replace(upper(env.value), "-", "_")
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.economics[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

# ── action-item-engine (:8002) — internal-only; no HTTP health endpoint
# exists in the service, so no startup/liveness probe is configured here —
# Cloud Run's default TCP probe on container_port is sufficient. scale is
# pinned to min=max=1 in var.containers_scale's default (see root
# variables.tf) because it runs an in-process AsyncIOScheduler that must
# never run in more than one instance at a time.
# ────────────────────────────────────────────────────────────────────────────
resource "google_cloud_run_v2_service" "action_item_engine" {
  name     = "${var.name_prefix}-action-item-engine"
  location = var.region
  labels   = var.tags
  ingress  = "INGRESS_TRAFFIC_INTERNAL_ONLY"

  template {
    service_account = google_service_account.action_item_engine.email
    scaling {
      min_instance_count = var.scale["action_item_engine"].min
      max_instance_count = var.scale["action_item_engine"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${var.artifact_registry_url}/${var.action_item_engine_image}"
      ports {
        container_port = var.action_item_engine_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.action_item_engine.cpu
          memory = local.cpu_mem.action_item_engine.memory
        }
      }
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
          name = replace(upper(env.value), "-", "_")
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.action_item_engine[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

# ── control-plane (:8003) — internal-only; runs `alembic upgrade head` in
# its own Dockerfile CMD before serving, gated by RUN_MIGRATIONS_ON_STARTUP.
# ────────────────────────────────────────────────────────────────────────────
resource "google_cloud_run_v2_service" "control_plane" {
  name     = "${var.name_prefix}-control-plane"
  location = var.region
  labels   = var.tags
  ingress  = "INGRESS_TRAFFIC_INTERNAL_ONLY"

  template {
    service_account = google_service_account.control_plane.email
    scaling {
      min_instance_count = var.scale["control_plane"].min
      max_instance_count = var.scale["control_plane"].max
    }
    vpc_access {
      connector = google_vpc_access_connector.main.id
      egress    = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = "${var.artifact_registry_url}/${var.control_plane_image}"
      ports {
        container_port = var.control_plane_target_port
      }
      resources {
        limits = {
          cpu    = local.cpu_mem.control_plane.cpu
          memory = local.cpu_mem.control_plane.memory
        }
      }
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
          name = replace(upper(env.value), "-", "_")
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.control_plane[env.value].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "gateway_fqdn" {
  value = google_cloud_run_v2_service.gateway.uri
}
output "model_hub_fqdn" {
  value = google_cloud_run_v2_service.model_hub.uri
}
output "dashboard_fqdn" {
  value = google_cloud_run_v2_service.dashboard.uri
}
output "opa_internal_url" {
  value = google_cloud_run_v2_service.opa.uri
}
output "economics_internal_url" {
  value = google_cloud_run_v2_service.economics.uri
}
output "action_item_engine_internal_url" {
  value = google_cloud_run_v2_service.action_item_engine.uri
}
output "control_plane_internal_url" {
  value = google_cloud_run_v2_service.control_plane.uri
}
output "dashboard_armor_url" {
  description = "Public dashboard URL via the Cloud Armor-fronted serverless NEG + global LB (see ./cloud_armor.tf). This is now the ONLY external path to the dashboard since its Cloud Run ingress is INTERNAL_LOAD_BALANCING."
  value       = "http://${google_compute_global_address.dashboard.address}"
}
