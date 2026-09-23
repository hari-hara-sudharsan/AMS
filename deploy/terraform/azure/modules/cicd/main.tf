###############################################################################
# CI/CD — build + push via Azure Container Registry Tasks (ACR Tasks).
#
# One azurerm_container_registry_task per buildable service (6 total): each
# task's `docker_step` builds that service's Dockerfile straight from a git
# context (`<repo>.git#<branch>:<subfolder>`) and pushes the built image to
# the ACR referenced by `data.azurerm_container_registry.acr` in root data.tf
# — no local docker build, no separate CI runner needed for the build step
# itself. `opa` is NOT included here: it has no Dockerfile in this repo (public
# upstream image `openpolicyagent/opa`), so there's nothing for ACR Tasks to
# build.
#
# FAVORABLE NOTE vs. the AWS/GCP ports of this same redesign: ACR Tasks'
# `source_trigger` + a git-context PAT (`github_pat_token`) authenticates
# entirely via Terraform — there is NO manual browser-based OAuth handshake
# step required (unlike AWS CodeStar Connections, which needs a one-time
# console "Complete handshake" click, or GCP Cloud Build's GitHub App
# installation flow). This whole module can be created in one `terraform
# apply` with no manual follow-up.
#
# KNOWN GAP — NOT IMPLEMENTED HERE: ACR Tasks has no built-in "call
# `az containerapp update` after a successful build" step (unlike AWS
# CodeBuild's post_build phase or GCP Cloud Build's chained build steps).
# Redeploying the running Container App onto the freshly-pushed image is a
# deliberate follow-up, e.g. via an Azure Automation runbook or a Logic App
# webhook triggered off ACR's own Event Grid "ImagePushed" topic — not faked
# or approximated here. Until that follow-up exists, a successful ACR Task
# build does NOT automatically roll out to the corresponding Container App;
# an operator (or that follow-up automation) must trigger the Container App
# revision update separately (e.g. `az containerapp update --image ...`).
###############################################################################

locals {
  # service key -> Dockerfile's containing folder (git context subpath) + the
  # image name ACR Tasks pushes to (module.container_apps' *_image variables
  # are expected to reference these same repository names).
  services = {
    economics = {
      context_subpath = "services/economics"
      image_name       = "aep/economics"
    }
    action_item_engine = {
      context_subpath = "services/action-item-engine"
      image_name       = "aep/action-item-engine"
    }
    control_plane = {
      context_subpath = "services/control-plane"
      image_name       = "aep/control-plane"
    }
    model_hub = {
      context_subpath = "services/compressor"
      image_name       = "aep/model-hub"
    }
    dashboard = {
      context_subpath = "apps/dashboard"
      image_name       = "aep-dashboard"
    }
    gateway = {
      context_subpath = "services/gateway"
      image_name       = "aep/gateway"
    }
  }
}

resource "azurerm_container_registry_task" "economics" {
  name                   = "${var.name_prefix}-build-economics"
  container_registry_id  = var.acr_id
  tags                   = var.tags

  platform {
    os = "Linux"
  }

  docker_step {
    dockerfile_path      = "Dockerfile"
    context_path         = "${var.github_repo_url}#${var.deploy_branch}:${local.services.economics.context_subpath}"
    context_access_token = var.github_pat_token
    image_names          = ["${local.services.economics.image_name}:{{.Run.ID}}", "${local.services.economics.image_name}:latest"]
    push_enabled         = true
  }

  source_trigger {
    name           = "github-push"
    events         = ["commit"]
    source_type    = "Github"
    repository_url = var.github_repo_url
    branch         = var.deploy_branch

    authentication {
      token      = var.github_pat_token
      token_type = "PAT"
    }
  }
}

resource "azurerm_container_registry_task" "action_item_engine" {
  name                   = "${var.name_prefix}-build-action-item-engine"
  container_registry_id  = var.acr_id
  tags                   = var.tags

  platform {
    os = "Linux"
  }

  docker_step {
    dockerfile_path      = "Dockerfile"
    context_path         = "${var.github_repo_url}#${var.deploy_branch}:${local.services.action_item_engine.context_subpath}"
    context_access_token = var.github_pat_token
    image_names          = ["${local.services.action_item_engine.image_name}:{{.Run.ID}}", "${local.services.action_item_engine.image_name}:latest"]
    push_enabled         = true
  }

  source_trigger {
    name           = "github-push"
    events         = ["commit"]
    source_type    = "Github"
    repository_url = var.github_repo_url
    branch         = var.deploy_branch

    authentication {
      token      = var.github_pat_token
      token_type = "PAT"
    }
  }
}

resource "azurerm_container_registry_task" "control_plane" {
  name                   = "${var.name_prefix}-build-control-plane"
  container_registry_id  = var.acr_id
  tags                   = var.tags

  platform {
    os = "Linux"
  }

  docker_step {
    dockerfile_path      = "Dockerfile"
    context_path         = "${var.github_repo_url}#${var.deploy_branch}:${local.services.control_plane.context_subpath}"
    context_access_token = var.github_pat_token
    image_names          = ["${local.services.control_plane.image_name}:{{.Run.ID}}", "${local.services.control_plane.image_name}:latest"]
    push_enabled         = true
  }

  source_trigger {
    name           = "github-push"
    events         = ["commit"]
    source_type    = "Github"
    repository_url = var.github_repo_url
    branch         = var.deploy_branch

    authentication {
      token      = var.github_pat_token
      token_type = "PAT"
    }
  }
}

# compressor service — Container Apps side calls this app "model_hub"
# (confirmed correct naming, kept as-is; see modules/container_apps).
resource "azurerm_container_registry_task" "model_hub" {
  name                   = "${var.name_prefix}-build-model-hub"
  container_registry_id  = var.acr_id
  tags                   = var.tags

  platform {
    os = "Linux"
  }

  docker_step {
    dockerfile_path      = "Dockerfile"
    context_path         = "${var.github_repo_url}#${var.deploy_branch}:${local.services.model_hub.context_subpath}"
    context_access_token = var.github_pat_token
    image_names          = ["${local.services.model_hub.image_name}:{{.Run.ID}}", "${local.services.model_hub.image_name}:latest"]
    push_enabled         = true
  }

  source_trigger {
    name           = "github-push"
    events         = ["commit"]
    source_type    = "Github"
    repository_url = var.github_repo_url
    branch         = var.deploy_branch

    authentication {
      token      = var.github_pat_token
      token_type = "PAT"
    }
  }
}

resource "azurerm_container_registry_task" "dashboard" {
  name                   = "${var.name_prefix}-build-dashboard"
  container_registry_id  = var.acr_id
  tags                   = var.tags

  platform {
    os = "Linux"
  }

  docker_step {
    dockerfile_path      = "Dockerfile"
    context_path         = "${var.github_repo_url}#${var.deploy_branch}:${local.services.dashboard.context_subpath}"
    context_access_token = var.github_pat_token
    image_names          = ["${local.services.dashboard.image_name}:{{.Run.ID}}", "${local.services.dashboard.image_name}:latest"]
    push_enabled         = true
  }

  source_trigger {
    name           = "github-push"
    events         = ["commit"]
    source_type    = "Github"
    repository_url = var.github_repo_url
    branch         = var.deploy_branch

    authentication {
      token      = var.github_pat_token
      token_type = "PAT"
    }
  }
}

resource "azurerm_container_registry_task" "gateway" {
  name                   = "${var.name_prefix}-build-gateway"
  container_registry_id  = var.acr_id
  tags                   = var.tags

  platform {
    os = "Linux"
  }

  docker_step {
    dockerfile_path      = "Dockerfile"
    context_path         = "${var.github_repo_url}#${var.deploy_branch}:${local.services.gateway.context_subpath}"
    context_access_token = var.github_pat_token
    image_names          = ["${local.services.gateway.image_name}:{{.Run.ID}}", "${local.services.gateway.image_name}:latest"]
    push_enabled         = true
  }

  source_trigger {
    name           = "github-push"
    events         = ["commit"]
    source_type    = "Github"
    repository_url = var.github_repo_url
    branch         = var.deploy_branch

    authentication {
      token      = var.github_pat_token
      token_type = "PAT"
    }
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "task_ids" {
  value = {
    economics           = azurerm_container_registry_task.economics.id
    action_item_engine  = azurerm_container_registry_task.action_item_engine.id
    control_plane       = azurerm_container_registry_task.control_plane.id
    model_hub           = azurerm_container_registry_task.model_hub.id
    dashboard           = azurerm_container_registry_task.dashboard.id
    gateway             = azurerm_container_registry_task.gateway.id
  }
}
