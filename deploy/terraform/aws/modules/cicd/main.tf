###############################################################################
# CI/CD — one aws_codebuild_project per buildable service (6 total: economics,
# action_item_engine, control_plane, model_hub/compressor, dashboard, gateway
# — opa is excluded, it's the public openpolicyagent/opa upstream image, no
# Dockerfile in this repo). Each project builds that service's own Dockerfile,
# tags the image with the git commit SHA AND :latest, pushes both to
# var.ecr_repository_url, then best-effort force-new-deploys the matching ECS
# service (modules/containers) so :latest rolls out without a second
# `terraform apply`.
#
# *** REQUIRES A ONE-TIME MANUAL STEP — Terraform cannot complete this ***
# All 6 projects share ONE aws_codestarconnections_connection, which
# Terraform can only create in PENDING status. AWS's GitHub App OAuth
# handshake has no Terraform-automatable API — a human MUST open the AWS
# Console (Developer Tools -> Settings -> Connections), find this
# connection, and click "Update pending connection" to authorize the
# CTS-Retail-Intern-25 GitHub org once. No build in any of the 6 projects
# below will run until that click happens. See ../../README.md's
# known-gaps section.
###############################################################################

data "aws_region" "current" {}
data "aws_caller_identity" "current" {}

locals {
  # dockerfile/context are relative to the repo root — every service's
  # Dockerfile except gateway's is written to build with its OWN directory as
  # context (COPY paths relative to e.g. services/economics/); gateway's
  # Dockerfile instead COPYs "services/gateway/" as a path prefix, so it
  # requires the repo root as build context. Confirmed from each Dockerfile's
  # COPY instructions this session — not assumed.
  services = {
    economics = {
      dockerfile      = "services/economics/Dockerfile"
      context         = "services/economics"
      path_filter     = "^services/economics/.*"
      ecr_repo_name   = split(":", var.economics_image)[0]
      ecs_service_key = "economics"
    }
    action_item_engine = {
      dockerfile      = "services/action-item-engine/Dockerfile"
      context         = "services/action-item-engine"
      path_filter     = "^services/action-item-engine/.*"
      ecr_repo_name   = split(":", var.action_item_engine_image)[0]
      ecs_service_key = "action_item_engine"
    }
    control_plane = {
      dockerfile      = "services/control-plane/Dockerfile"
      context         = "services/control-plane"
      path_filter     = "^services/control-plane/.*"
      ecr_repo_name   = split(":", var.control_plane_image)[0]
      ecs_service_key = "control_plane"
    }
    model_hub = {
      dockerfile      = "services/compressor/Dockerfile"
      context         = "services/compressor"
      path_filter     = "^services/compressor/.*"
      ecr_repo_name   = split(":", var.model_hub_image)[0]
      ecs_service_key = "model_hub"
    }
    dashboard = {
      dockerfile      = "apps/dashboard/Dockerfile"
      context         = "apps/dashboard"
      path_filter     = "^apps/dashboard/.*"
      ecr_repo_name   = split(":", var.dashboard_image)[0]
      ecs_service_key = "dashboard"
    }
    gateway = {
      dockerfile      = "services/gateway/Dockerfile"
      context         = "."
      path_filter     = "^services/gateway/.*"
      ecr_repo_name   = split(":", var.gateway_image)[0]
      ecs_service_key = "gateway"
    }
  }

  # Inline buildspecs (source.buildspec, not a committed buildspec.yml) so a
  # single Terraform apply fully defines each project's build behavior.
  buildspecs = {
    for k, v in local.services : k => yamlencode({
      version = "0.2"
      phases = {
        pre_build = {
          commands = [
            "aws ecr get-login-password --region ${data.aws_region.current.name} | docker login --username AWS --password-stdin ${var.ecr_repository_url}",
            "COMMIT_SHA=$(echo $CODEBUILD_RESOLVED_SOURCE_VERSION | cut -c1-12)",
            "IMAGE_REPO=${var.ecr_repository_url}/${v.ecr_repo_name}",
          ]
        }
        build = {
          commands = [
            "docker build -f ${v.dockerfile} -t $IMAGE_REPO:$COMMIT_SHA -t $IMAGE_REPO:latest ${v.context}",
          ]
        }
        post_build = {
          commands = [
            "docker push $IMAGE_REPO:$COMMIT_SHA",
            "docker push $IMAGE_REPO:latest",
            # Best-effort: force the ECS service to relaunch tasks, which
            # re-pulls :latest. `|| true` so a redeploy hiccup never fails
            # the build (the image is already pushed by this point).
            "aws ecs update-service --cluster ${var.cluster_name} --service ${var.ecs_service_names[v.ecs_service_key]} --region ${data.aws_region.current.name} --force-new-deployment || true",
          ]
        }
      }
    })
  }
}

# ── Shared source connection — see header comment: PENDING until manually
# authorized in the Console. ────────────────────────────────────────────────
resource "aws_codestarconnections_connection" "github" {
  name          = "${var.name_prefix}-github"
  provider_type = "GitHub"
  tags          = var.tags
}

# ── CodeBuild service role, shared by all 6 projects ───────────────────────
resource "aws_iam_role" "codebuild" {
  name = "${var.name_prefix}-codebuild"
  tags = var.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "codebuild.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "codebuild" {
  name = "${var.name_prefix}-codebuild-policy"
  role = aws_iam_role.codebuild.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "Logs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "*"
      },
      {
        Sid      = "EcrAuth"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        # var.ecr_repository_url is a registry HOST (account.dkr.ecr.region.
        # amazonaws.com), not per-repo ARNs — the individual ECR repositories
        # it fronts are external to this stack (see root variables.tf's
        # ecr_repository_url description), so there is no aws_ecr_repository
        # resource/data source here to scope this to specific repo ARNs.
        # Revisit if/when repo creation is brought into this Terraform.
        Sid    = "EcrPushPull"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage",
          "ecr:PutImage",
          "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload",
        ]
        Resource = "*"
      },
      {
        Sid    = "EcsRedeploy"
        Effect = "Allow"
        Action = ["ecs:UpdateService"]
        Resource = [
          for k, v in local.services :
          "arn:aws:ecs:${data.aws_region.current.name}:${data.aws_caller_identity.current.account_id}:service/${var.cluster_name}/${var.ecs_service_names[v.ecs_service_key]}"
        ]
      },
      {
        Sid      = "GithubConnection"
        Effect   = "Allow"
        Action   = ["codestar-connections:UseConnection"]
        Resource = aws_codestarconnections_connection.github.arn
      },
    ]
  })
}

# ── One CodeBuild project per buildable service ────────────────────────────
resource "aws_codebuild_project" "svc" {
  for_each      = local.services
  name          = "${var.name_prefix}-${replace(each.key, "_", "-")}-build"
  description   = "Builds ${each.key}'s Dockerfile, pushes :<commit-sha> and :latest to ECR, best-effort force-new-deploys its ECS service."
  service_role  = aws_iam_role.codebuild.arn
  build_timeout = 30
  tags          = var.tags

  artifacts {
    type = "NO_ARTIFACTS"
  }

  environment {
    compute_type    = "BUILD_GENERAL1_SMALL"
    image           = "aws/codebuild/standard:7.0"
    type            = "LINUX_CONTAINER"
    privileged_mode = true # required: buildspec runs `docker build`
  }

  source {
    type            = "GITHUB"
    location        = "https://github.com/${var.github_repository}.git"
    git_clone_depth = 1
    buildspec       = local.buildspecs[each.key]

    auth {
      type     = "CODECONNECTIONS"
      resource = aws_codestarconnections_connection.github.arn
    }
  }
}

# ── Webhook per project — PUSH to var.deploy_branch, scoped to that
# service's own directory so pushing to one service doesn't rebuild all six.
resource "aws_codebuild_webhook" "svc" {
  for_each     = local.services
  project_name = aws_codebuild_project.svc[each.key].name

  filter_group {
    filter {
      type    = "EVENT"
      pattern = "PUSH"
    }
    filter {
      type    = "HEAD_REF"
      pattern = "^refs/heads/${var.deploy_branch}$"
    }
    filter {
      type    = "FILE_PATH"
      pattern = each.value.path_filter
    }
  }
}

output "codestar_connection_arn" {
  description = "Requires one-time manual authorization — see this module's header comment."
  value       = aws_codestarconnections_connection.github.arn
}

output "project_names" {
  value = { for k, p in aws_codebuild_project.svc : k => p.name }
}
