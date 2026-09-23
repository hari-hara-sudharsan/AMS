###############################################################################
# CI/CD — Cloud Build. One google_cloudbuild_trigger per buildable service:
# economics, action_item_engine, control_plane, model_hub (compressor),
# dashboard, gateway. opa is NOT built here — it runs a public upstream image
# (openpolicyagent/opa), there is no Dockerfile for it in this repo.
#
# Each trigger: docker build (against that service's own Dockerfile/context)
# -> tag :$SHORT_SHA and :latest -> push both to var.artifact_registry_url ->
# best-effort `gcloud run deploy` of the freshly-pushed :$SHORT_SHA tag. Scoped
# to a `push` event on var.deploy_branch, filtered by `included_files` to that
# service's own directory so one service's push doesn't rebuild all six.
#
# ── The GitHub App installation gap (read before relying on this) ──────────
# google_cloudbuildv2_connection below creates the CONNECTION resource, which
# needs a GitHub PAT (var.github_pat) as its bootstrap authorizer credential.
# That alone is NOT enough for Cloud Build to read/build this repo: GCP's
# "Google Cloud Build" GitHub App must ALSO be installed and authorized on the
# repo's org/user via a console-provided URL (exposed here as
# `github_connection_installation_uri`), which is a manual, one-time,
# click-through OAuth/App-install handshake. Terraform has no API to complete
# it. Until that's done, the connection stays in a pending state and no
# trigger will actually fire. This is a real, unavoidable GCP limitation, not
# an oversight — see ../../README.md's known gaps.
#
# var.tags is accepted for interface consistency with the other modules in
# this stack but NOT applied here: google_cloudbuild_trigger/
# google_cloudbuildv2_connection/_repository don't take a labels/tags
# argument in the provider version pinned in ../../versions.tf (same
# rationale as modules/network's header comment).
###############################################################################

data "google_project" "current" {}

locals {
  cloudbuild_sa = "${data.google_project.current.number}@cloudbuild.gserviceaccount.com"

  services = {
    gateway = {
      dir         = "services/gateway"
      image_repo  = "aep/gateway"
      run_service = "${var.name_prefix}-gateway"
    }
    model_hub = {
      dir         = "services/compressor"
      image_repo  = "aep/model-hub"
      run_service = "${var.name_prefix}-model-hub"
    }
    dashboard = {
      dir         = "apps/dashboard"
      image_repo  = "aep-dashboard"
      run_service = "${var.name_prefix}-dashboard"
    }
    economics = {
      dir         = "services/economics"
      image_repo  = "aep/economics"
      run_service = "${var.name_prefix}-economics"
    }
    action_item_engine = {
      dir         = "services/action-item-engine"
      image_repo  = "aep/action-item-engine"
      run_service = "${var.name_prefix}-action-item-engine"
    }
    control_plane = {
      dir         = "services/control-plane"
      image_repo  = "aep/control-plane"
      run_service = "${var.name_prefix}-control-plane"
    }
  }
}

# ── GitHub PAT, seeded to Secret Manager as the connection's bootstrap
# authorizer credential ──────────────────────────────────────────────────────
resource "google_secret_manager_secret" "github_pat" {
  secret_id = "${var.name_prefix}-cicd-github-pat"
  replication {
    auto {}
  }
}
resource "google_secret_manager_secret_version" "github_pat" {
  secret      = google_secret_manager_secret.github_pat.id
  secret_data = var.github_pat
}
resource "google_secret_manager_secret_iam_member" "github_pat_cloudbuild_agent" {
  secret_id = google_secret_manager_secret.github_pat.id
  role      = "roles/secretmanager.secretAccessor"
  # Cloud Build's v2-repository service agent, not the classic build SA above.
  member = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-cloudbuild.gserviceaccount.com"
}

# ── Shared GitHub connection + repository, referenced by all 6 triggers ────
resource "google_cloudbuildv2_connection" "github" {
  location = var.region
  name     = "${var.name_prefix}-github-connection"

  github_config {
    app_installation_id = var.github_app_installation_id
    authorizer_credential {
      oauth_token_secret_version = google_secret_manager_secret_version.github_pat.id
    }
  }

  depends_on = [google_secret_manager_secret_iam_member.github_pat_cloudbuild_agent]
}

resource "google_cloudbuildv2_repository" "repo" {
  name              = "${var.name_prefix}-repo"
  location          = var.region
  parent_connection = google_cloudbuildv2_connection.github.name
  remote_uri        = var.repo_https_url
}

# ── One trigger per buildable service ───────────────────────────────────────
resource "google_cloudbuild_trigger" "svc" {
  for_each = local.services

  name     = "${var.name_prefix}-build-${replace(each.key, "_", "-")}"
  location = var.region

  repository_event_config {
    repository = google_cloudbuildv2_repository.repo.id
    push {
      branch = "^${var.deploy_branch}$"
    }
  }

  included_files = ["${each.value.dir}/**"]

  build {
    step {
      id   = "build"
      name = "gcr.io/cloud-builders/docker"
      args = [
        "build",
        "-f", "${each.value.dir}/Dockerfile",
        "-t", "${var.artifact_registry_url}/${each.value.image_repo}:$SHORT_SHA",
        "-t", "${var.artifact_registry_url}/${each.value.image_repo}:latest",
        each.value.dir,
      ]
    }
    step {
      id         = "push-sha"
      name       = "gcr.io/cloud-builders/docker"
      args       = ["push", "${var.artifact_registry_url}/${each.value.image_repo}:$SHORT_SHA"]
      wait_for   = ["build"]
    }
    step {
      id         = "push-latest"
      name       = "gcr.io/cloud-builders/docker"
      args       = ["push", "${var.artifact_registry_url}/${each.value.image_repo}:latest"]
      wait_for   = ["build"]
    }
    step {
      id         = "deploy"
      name       = "gcr.io/google.com/cloudsdktool/cloud-sdk:slim"
      entrypoint = "gcloud"
      args = [
        "run", "deploy", each.value.run_service,
        "--image", "${var.artifact_registry_url}/${each.value.image_repo}:$SHORT_SHA",
        "--region", var.region,
        "--quiet",
      ]
      wait_for = ["push-sha"]
    }
    images = [
      "${var.artifact_registry_url}/${each.value.image_repo}:$SHORT_SHA",
      "${var.artifact_registry_url}/${each.value.image_repo}:latest",
    ]
  }
}

# ── IAM the Cloud Build SA needs to push images + best-effort redeploy ─────
resource "google_project_iam_member" "cloudbuild_ar_writer" {
  project = var.project_id
  role    = "roles/artifactregistry.writer"
  member  = "serviceAccount:${local.cloudbuild_sa}"
}

# Scoped to each specific Cloud Run service (not project-wide run.admin) —
# least privilege for the final `gcloud run deploy` step.
resource "google_cloud_run_v2_service_iam_member" "cloudbuild_deployer" {
  for_each = local.services
  project  = var.project_id
  location = var.region
  name     = each.value.run_service
  role     = "roles/run.developer"
  member   = "serviceAccount:${local.cloudbuild_sa}"
}
