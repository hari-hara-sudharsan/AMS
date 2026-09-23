###############################################################################
# CI/CD — OCI DevOps Build Pipelines. Builds+pushes 6 of AEP's 8 service
# images to OCIR on push to var.deploy_branch: economics, action_item_engine,
# control_plane (the 3 services that used to be built on-box by the deleted
# backend VM's docker-compose), model_hub (compressor), dashboard, gateway.
# opa is excluded — no Dockerfile in this repo (public upstream image only,
# see var.opa_image in the containers module).
#
# Resource shapes below (oci_devops_project, oci_devops_connection,
# oci_devops_build_pipeline, oci_devops_build_pipeline_stage,
# oci_devops_trigger) were checked against the OCI Terraform provider docs
# this session (registry.terraform.io / docs.oracle.com), NOT against a live
# pipeline run — no OCI tenancy or terraform CLI was available. Treat this
# module with the same "unvalidated" caveat as the rest of this port; see
# ../../README.md's known gaps.
#
# NOTABLY FAVORABLE vs. the AWS/GCP ports: OCI's GitHub connection
# (oci_devops_connection, connection_type = GITHUB_ACCESS_TOKEN) is created
# ENTIRELY by Terraform, authenticating via a stored PAT (var.github_pat,
# seeded to Vault by the root module, referenced here only by its secret
# OCID). There is NO manual browser-based OAuth-app-installation step the
# way AWS CodeStar Connections requires ("complete the handshake in the AWS
# console") or GCP Cloud Build's GitHub App installation requires. This is a
# genuinely simpler story than either of those two clouds.
###############################################################################

resource "oci_devops_project" "aep" {
  compartment_id = var.compartment_ocid
  name           = "${var.name_prefix}-cicd"
  description    = "AEP build+push pipelines: economics, action-item-engine, control-plane, compressor (model_hub), dashboard, gateway."
  freeform_tags  = var.tags
}

# ── GitHub connection — fully Terraform-managed, PAT-based, no manual OAuth
#    step (see the module header note above).
resource "oci_devops_connection" "github" {
  project_id      = oci_devops_project.aep.id
  connection_type = "GITHUB_ACCESS_TOKEN"
  display_name    = "${var.name_prefix}-github"
  description     = "GitHub PAT connection (var.github_pat, stored in Vault) — authenticates OCI DevOps' source pulls on push."
  access_token    = var.github_pat_secret_id # OCID of the Vault secret holding the PAT, NOT the raw token
  freeform_tags   = var.tags
}

###############################################################################
# economics — services/economics/Dockerfile, :8001
###############################################################################
resource "oci_devops_build_pipeline" "economics" {
  project_id    = oci_devops_project.aep.id
  display_name  = "${var.name_prefix}-build-economics"
  description   = "Build+push services/economics/Dockerfile to OCIR."
  freeform_tags = var.tags

  build_pipeline_parameters {
    items {
      name          = "IMAGE_URL"
      default_value = "${var.ocir_repository_url}/${var.economics_image}"
      description   = "Fully-qualified OCIR image path this pipeline builds+tags+pushes."
    }
  }
}

resource "oci_devops_build_pipeline_stage" "economics" {
  build_pipeline_id         = oci_devops_build_pipeline.economics.id
  build_pipeline_stage_type = "BUILD"
  display_name              = "build-economics"
  freeform_tags              = var.tags

  build_pipeline_stage_predecessor_collection {
    items {
      id = oci_devops_build_pipeline.economics.id
    }
  }

  build_source_collection {
    items {
      connection_type = "GITHUB"
      connection_id   = oci_devops_connection.github.id
      name            = "aep-source"
      repository_url  = var.github_repository_url
      branch          = var.deploy_branch
    }
  }

  image                 = var.build_runner_image
  build_spec_file       = "deploy/ci/oci/economics/build_spec.yaml"
  primary_build_source  = "aep-source"

  build_runner_shape_config {
    build_runner_type = "DEFAULT"
  }

  stage_execution_timeout_in_seconds = 1200
}

resource "oci_devops_trigger" "economics" {
  project_id      = oci_devops_project.aep.id
  trigger_source  = "GITHUB"
  connection_id   = oci_devops_connection.github.id
  display_name    = "${var.name_prefix}-trigger-economics"
  freeform_tags   = var.tags

  actions {
    type               = "TRIGGER_BUILD_PIPELINE"
    build_pipeline_id  = oci_devops_build_pipeline.economics.id

    filter {
      trigger_source = "GITHUB"
      events         = ["PUSH"]

      include {
        head_ref = var.deploy_branch
        file_filter {
          file_paths = ["services/economics/**"]
        }
      }
      exclude {
        file_filter {
          file_paths = ["services/economics/tests/**"]
        }
      }
    }
  }
}

###############################################################################
# action_item_engine — services/action-item-engine/Dockerfile, :8002
###############################################################################
resource "oci_devops_build_pipeline" "action_item_engine" {
  project_id    = oci_devops_project.aep.id
  display_name  = "${var.name_prefix}-build-action-item-engine"
  description   = "Build+push services/action-item-engine/Dockerfile to OCIR."
  freeform_tags = var.tags

  build_pipeline_parameters {
    items {
      name          = "IMAGE_URL"
      default_value = "${var.ocir_repository_url}/${var.action_item_engine_image}"
      description   = "Fully-qualified OCIR image path this pipeline builds+tags+pushes."
    }
  }
}

resource "oci_devops_build_pipeline_stage" "action_item_engine" {
  build_pipeline_id         = oci_devops_build_pipeline.action_item_engine.id
  build_pipeline_stage_type = "BUILD"
  display_name              = "build-action-item-engine"
  freeform_tags              = var.tags

  build_pipeline_stage_predecessor_collection {
    items {
      id = oci_devops_build_pipeline.action_item_engine.id
    }
  }

  build_source_collection {
    items {
      connection_type = "GITHUB"
      connection_id   = oci_devops_connection.github.id
      name            = "aep-source"
      repository_url  = var.github_repository_url
      branch          = var.deploy_branch
    }
  }

  image                 = var.build_runner_image
  build_spec_file       = "deploy/ci/oci/action-item-engine/build_spec.yaml"
  primary_build_source  = "aep-source"

  build_runner_shape_config {
    build_runner_type = "DEFAULT"
  }

  stage_execution_timeout_in_seconds = 1200
}

resource "oci_devops_trigger" "action_item_engine" {
  project_id      = oci_devops_project.aep.id
  trigger_source  = "GITHUB"
  connection_id   = oci_devops_connection.github.id
  display_name    = "${var.name_prefix}-trigger-action-item-engine"
  freeform_tags   = var.tags

  actions {
    type               = "TRIGGER_BUILD_PIPELINE"
    build_pipeline_id  = oci_devops_build_pipeline.action_item_engine.id

    filter {
      trigger_source = "GITHUB"
      events         = ["PUSH"]

      include {
        head_ref = var.deploy_branch
        file_filter {
          file_paths = ["services/action-item-engine/**"]
        }
      }
      exclude {
        file_filter {
          file_paths = ["services/action-item-engine/tests/**"]
        }
      }
    }
  }
}

###############################################################################
# control_plane — services/control-plane/Dockerfile, :8003
###############################################################################
resource "oci_devops_build_pipeline" "control_plane" {
  project_id    = oci_devops_project.aep.id
  display_name  = "${var.name_prefix}-build-control-plane"
  description   = "Build+push services/control-plane/Dockerfile to OCIR."
  freeform_tags = var.tags

  build_pipeline_parameters {
    items {
      name          = "IMAGE_URL"
      default_value = "${var.ocir_repository_url}/${var.control_plane_image}"
      description   = "Fully-qualified OCIR image path this pipeline builds+tags+pushes."
    }
  }
}

resource "oci_devops_build_pipeline_stage" "control_plane" {
  build_pipeline_id         = oci_devops_build_pipeline.control_plane.id
  build_pipeline_stage_type = "BUILD"
  display_name              = "build-control-plane"
  freeform_tags              = var.tags

  build_pipeline_stage_predecessor_collection {
    items {
      id = oci_devops_build_pipeline.control_plane.id
    }
  }

  build_source_collection {
    items {
      connection_type = "GITHUB"
      connection_id   = oci_devops_connection.github.id
      name            = "aep-source"
      repository_url  = var.github_repository_url
      branch          = var.deploy_branch
    }
  }

  image                 = var.build_runner_image
  build_spec_file       = "deploy/ci/oci/control-plane/build_spec.yaml"
  primary_build_source  = "aep-source"

  build_runner_shape_config {
    build_runner_type = "DEFAULT"
  }

  stage_execution_timeout_in_seconds = 1200
}

resource "oci_devops_trigger" "control_plane" {
  project_id      = oci_devops_project.aep.id
  trigger_source  = "GITHUB"
  connection_id   = oci_devops_connection.github.id
  display_name    = "${var.name_prefix}-trigger-control-plane"
  freeform_tags   = var.tags

  actions {
    type               = "TRIGGER_BUILD_PIPELINE"
    build_pipeline_id  = oci_devops_build_pipeline.control_plane.id

    filter {
      trigger_source = "GITHUB"
      events         = ["PUSH"]

      include {
        head_ref = var.deploy_branch
        file_filter {
          file_paths = ["services/control-plane/**"]
        }
      }
      exclude {
        file_filter {
          file_paths = ["services/control-plane/tests/**"]
        }
      }
    }
  }
}

###############################################################################
# model_hub (compressor) — services/compressor/Dockerfile, :8004. Same
# "model_hub is confusingly the compressor service" identification as the
# containers module — not renamed here either.
###############################################################################
resource "oci_devops_build_pipeline" "model_hub" {
  project_id    = oci_devops_project.aep.id
  display_name  = "${var.name_prefix}-build-model-hub"
  description   = "Build+push services/compressor/Dockerfile (the \"model_hub\" app) to OCIR."
  freeform_tags = var.tags

  build_pipeline_parameters {
    items {
      name          = "IMAGE_URL"
      default_value = "${var.ocir_repository_url}/${var.model_hub_image}"
      description   = "Fully-qualified OCIR image path this pipeline builds+tags+pushes."
    }
  }
}

resource "oci_devops_build_pipeline_stage" "model_hub" {
  build_pipeline_id         = oci_devops_build_pipeline.model_hub.id
  build_pipeline_stage_type = "BUILD"
  display_name              = "build-model-hub"
  freeform_tags              = var.tags

  build_pipeline_stage_predecessor_collection {
    items {
      id = oci_devops_build_pipeline.model_hub.id
    }
  }

  build_source_collection {
    items {
      connection_type = "GITHUB"
      connection_id   = oci_devops_connection.github.id
      name            = "aep-source"
      repository_url  = var.github_repository_url
      branch          = var.deploy_branch
    }
  }

  image                 = var.build_runner_image
  build_spec_file       = "deploy/ci/oci/compressor/build_spec.yaml"
  primary_build_source  = "aep-source"

  build_runner_shape_config {
    build_runner_type = "DEFAULT"
  }

  stage_execution_timeout_in_seconds = 1800 # LLMLingua-2/DeBERTa deps make this the heaviest image to build
}

resource "oci_devops_trigger" "model_hub" {
  project_id      = oci_devops_project.aep.id
  trigger_source  = "GITHUB"
  connection_id   = oci_devops_connection.github.id
  display_name    = "${var.name_prefix}-trigger-model-hub"
  freeform_tags   = var.tags

  actions {
    type               = "TRIGGER_BUILD_PIPELINE"
    build_pipeline_id  = oci_devops_build_pipeline.model_hub.id

    filter {
      trigger_source = "GITHUB"
      events         = ["PUSH"]

      include {
        head_ref = var.deploy_branch
        file_filter {
          file_paths = ["services/compressor/**"]
        }
      }
      exclude {
        file_filter {
          file_paths = ["services/compressor/tests/**"]
        }
      }
    }
  }
}

###############################################################################
# dashboard — apps/dashboard/Dockerfile, :3000
###############################################################################
resource "oci_devops_build_pipeline" "dashboard" {
  project_id    = oci_devops_project.aep.id
  display_name  = "${var.name_prefix}-build-dashboard"
  description   = "Build+push apps/dashboard/Dockerfile to OCIR."
  freeform_tags = var.tags

  build_pipeline_parameters {
    items {
      name          = "IMAGE_URL"
      default_value = "${var.ocir_repository_url}/${var.dashboard_image}"
      description   = "Fully-qualified OCIR image path this pipeline builds+tags+pushes."
    }
  }
}

resource "oci_devops_build_pipeline_stage" "dashboard" {
  build_pipeline_id         = oci_devops_build_pipeline.dashboard.id
  build_pipeline_stage_type = "BUILD"
  display_name              = "build-dashboard"
  freeform_tags              = var.tags

  build_pipeline_stage_predecessor_collection {
    items {
      id = oci_devops_build_pipeline.dashboard.id
    }
  }

  build_source_collection {
    items {
      connection_type = "GITHUB"
      connection_id   = oci_devops_connection.github.id
      name            = "aep-source"
      repository_url  = var.github_repository_url
      branch          = var.deploy_branch
    }
  }

  image                 = var.build_runner_image
  build_spec_file       = "deploy/ci/oci/dashboard/build_spec.yaml"
  primary_build_source  = "aep-source"

  build_runner_shape_config {
    build_runner_type = "DEFAULT"
  }

  stage_execution_timeout_in_seconds = 1800 # pnpm install + Next.js build
}

resource "oci_devops_trigger" "dashboard" {
  project_id      = oci_devops_project.aep.id
  trigger_source  = "GITHUB"
  connection_id   = oci_devops_connection.github.id
  display_name    = "${var.name_prefix}-trigger-dashboard"
  freeform_tags   = var.tags

  actions {
    type               = "TRIGGER_BUILD_PIPELINE"
    build_pipeline_id  = oci_devops_build_pipeline.dashboard.id

    filter {
      trigger_source = "GITHUB"
      events         = ["PUSH"]

      include {
        head_ref = var.deploy_branch
        file_filter {
          file_paths = ["apps/dashboard/**"]
        }
      }
      exclude {
        file_filter {
          file_paths = ["apps/dashboard/__tests__/**"]
        }
      }
    }
  }
}

###############################################################################
# gateway — services/gateway/Dockerfile, :4000
###############################################################################
resource "oci_devops_build_pipeline" "gateway" {
  project_id    = oci_devops_project.aep.id
  display_name  = "${var.name_prefix}-build-gateway"
  description   = "Build+push services/gateway/Dockerfile to OCIR."
  freeform_tags = var.tags

  build_pipeline_parameters {
    items {
      name          = "IMAGE_URL"
      default_value = "${var.ocir_repository_url}/${var.gateway_image}"
      description   = "Fully-qualified OCIR image path this pipeline builds+tags+pushes."
    }
  }
}

resource "oci_devops_build_pipeline_stage" "gateway" {
  build_pipeline_id         = oci_devops_build_pipeline.gateway.id
  build_pipeline_stage_type = "BUILD"
  display_name              = "build-gateway"
  freeform_tags              = var.tags

  build_pipeline_stage_predecessor_collection {
    items {
      id = oci_devops_build_pipeline.gateway.id
    }
  }

  build_source_collection {
    items {
      connection_type = "GITHUB"
      connection_id   = oci_devops_connection.github.id
      name            = "aep-source"
      repository_url  = var.github_repository_url
      branch          = var.deploy_branch
    }
  }

  image                 = var.build_runner_image
  build_spec_file       = "deploy/ci/oci/gateway/build_spec.yaml"
  primary_build_source  = "aep-source"

  build_runner_shape_config {
    build_runner_type = "DEFAULT"
  }

  stage_execution_timeout_in_seconds = 1200
}

resource "oci_devops_trigger" "gateway" {
  project_id      = oci_devops_project.aep.id
  trigger_source  = "GITHUB"
  connection_id   = oci_devops_connection.github.id
  display_name    = "${var.name_prefix}-trigger-gateway"
  freeform_tags   = var.tags

  actions {
    type               = "TRIGGER_BUILD_PIPELINE"
    build_pipeline_id  = oci_devops_build_pipeline.gateway.id

    filter {
      trigger_source = "GITHUB"
      events         = ["PUSH"]

      include {
        head_ref = var.deploy_branch
        file_filter {
          file_paths = ["services/gateway/**"]
        }
      }
      exclude {
        file_filter {
          file_paths = ["services/gateway/tests/**"]
        }
      }
    }
  }
}
