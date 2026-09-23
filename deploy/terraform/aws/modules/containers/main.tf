###############################################################################
# Containers — ECS Fargate, ALL EIGHT AEP apps (no backend VM in this design —
# see ../../README.md's history note). gateway/model_hub/dashboard keep their
# own dedicated ALB (external HTTP-only for the first pass, same known gap as
# before); opa/economics/action_item_engine/control_plane are internal-only,
# reached via Cloud Map private DNS (no ALB) — mirrors ../../azure/modules/
# container_apps' equivalent internal apps.
#
# gateway_secrets/dashboard_secrets/model_hub_secrets/economics_secrets/
# action_item_engine_secrets/control_plane_secrets are written to Secrets
# Manager and injected via ECS "secrets" (valueFrom), never as plaintext
# "environment" — stricter than the raw-value container-app "secret" resource
# the Azure port uses, and idiomatic for ECS.
#
# action_item_engine has NO /health endpoint (confirmed from source) — do not
# add an HTTP health check for it, ECS/ALB or container-level. It also MUST
# stay single-instance (scale min=max=1): AsyncIOScheduler is process-local
# (see the service's Dockerfile CMD --workers 1) — running N task instances
# would fire every scheduled rule N times per cycle. control_plane is also
# pinned to min=max=1 at the root containers_scale default: its Dockerfile CMD
# runs `alembic upgrade head` on every container start, and concurrent
# instances migrating simultaneously would race.
###############################################################################

locals {
  cpu_mem = {
    gateway             = { cpu = 512, memory = 1024 }
    dashboard           = { cpu = 512, memory = 1024 }
    model_hub           = { cpu = 4096, memory = 8192 }
    opa                 = { cpu = 256, memory = 512 }
    economics           = { cpu = 512, memory = 1024 }
    action_item_engine  = { cpu = 512, memory = 1024 }
    control_plane       = { cpu = 512, memory = 1024 }
  }

  gateway_fqdn   = aws_lb.gateway.dns_name
  model_hub_fqdn = aws_lb.model_hub.dns_name

  economics_internal_url          = "http://economics.${var.name_prefix}.local:${var.economics_target_port}"
  action_item_engine_internal_url = "http://action-item-engine.${var.name_prefix}.local:${var.action_item_engine_target_port}"
  control_plane_internal_url      = "http://control-plane.${var.name_prefix}.local:${var.control_plane_target_port}"

  dashboard_plain_env = {
    LITELLM_URL            = "http://${local.gateway_fqdn}"
    AEP_GATEWAY_URL        = "http://${local.gateway_fqdn}"
    ECONOMICS_SERVICE_URL  = local.economics_internal_url
    AIE_SERVICE_URL        = local.action_item_engine_internal_url
    ACTION_ITEM_ENGINE_URL = local.action_item_engine_internal_url
    CONTROL_PLANE_URL      = local.control_plane_internal_url
    COMPRESSOR_URL         = "http://${local.model_hub_fqdn}/models/llmlingua2"
    NEURO_USERS_TABLE      = "app_user"
    OPA_URL                = "http://opa.${var.name_prefix}.local:${var.opa_target_port}"
  }

  # ECONOMICS_SERVICE_URL is wired to economics' own Cloud Map address here —
  # NOT taken from var.action_item_engine_env, which only supplies the rest
  # (e.g. LITELLM_URL). Any ECONOMICS_SERVICE_URL key in that var is
  # intentionally overridden by the merge below.
  action_item_engine_plain_env = merge(
    var.action_item_engine_env,
    { ECONOMICS_SERVICE_URL = local.economics_internal_url },
  )
}

data "aws_region" "current" {}

resource "aws_ecs_cluster" "main" {
  name = "${var.name_prefix}-cluster"
  tags = var.tags
}

resource "aws_cloudwatch_log_group" "app" {
  for_each          = toset(["gateway", "opa", "model-hub", "dashboard", "economics", "action-item-engine", "control-plane"])
  name              = "/ecs/${var.name_prefix}/${each.key}"
  retention_in_days = 30
  tags              = var.tags
}

# ── Task execution role (ECR pull + log write) — shared by all 7 tasks ─────
resource "aws_iam_role" "task_exec" {
  name = "${var.name_prefix}-ecs-task-exec"
  tags = var.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy_attachment" "task_exec" {
  role       = aws_iam_role.task_exec.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# ── Secrets Manager entries for container-injected secrets ─────────────────
resource "aws_secretsmanager_secret" "gateway" {
  for_each = nonsensitive(toset([for k, v in var.gateway_secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/gateway/${each.key}"
  tags     = var.tags
}
resource "aws_secretsmanager_secret_version" "gateway" {
  for_each      = nonsensitive(toset([for k, v in var.gateway_secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.gateway[each.key].id
  secret_string = var.gateway_secrets[each.key]
}

resource "aws_secretsmanager_secret" "dashboard" {
  for_each = nonsensitive(toset([for k, v in var.dashboard_secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/dashboard/${each.key}"
  tags     = var.tags
}
resource "aws_secretsmanager_secret_version" "dashboard" {
  for_each      = nonsensitive(toset([for k, v in var.dashboard_secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.dashboard[each.key].id
  secret_string = var.dashboard_secrets[each.key]
}

resource "aws_secretsmanager_secret" "model_hub" {
  for_each = nonsensitive(toset([for k, v in var.model_hub_secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/model-hub/${each.key}"
  tags     = var.tags
}
resource "aws_secretsmanager_secret_version" "model_hub" {
  for_each      = nonsensitive(toset([for k, v in var.model_hub_secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.model_hub[each.key].id
  secret_string = var.model_hub_secrets[each.key]
}

resource "aws_secretsmanager_secret" "economics" {
  for_each = nonsensitive(toset([for k, v in var.economics_secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/economics/${each.key}"
  tags     = var.tags
}
resource "aws_secretsmanager_secret_version" "economics" {
  for_each      = nonsensitive(toset([for k, v in var.economics_secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.economics[each.key].id
  secret_string = var.economics_secrets[each.key]
}

resource "aws_secretsmanager_secret" "action_item_engine" {
  for_each = nonsensitive(toset([for k, v in var.action_item_engine_secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/action-item-engine/${each.key}"
  tags     = var.tags
}
resource "aws_secretsmanager_secret_version" "action_item_engine" {
  for_each      = nonsensitive(toset([for k, v in var.action_item_engine_secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.action_item_engine[each.key].id
  secret_string = var.action_item_engine_secrets[each.key]
}

resource "aws_secretsmanager_secret" "control_plane" {
  for_each = nonsensitive(toset([for k, v in var.control_plane_secrets : k if trimspace(v) != ""]))
  name     = "${var.name_prefix}/control-plane/${each.key}"
  tags     = var.tags
}
resource "aws_secretsmanager_secret_version" "control_plane" {
  for_each      = nonsensitive(toset([for k, v in var.control_plane_secrets : k if trimspace(v) != ""]))
  secret_id     = aws_secretsmanager_secret.control_plane[each.key].id
  secret_string = var.control_plane_secrets[each.key]
}

# Task execution role also needs read access to fetch secrets at task launch.
resource "aws_iam_role_policy" "task_exec_secrets" {
  name = "${var.name_prefix}-ecs-task-exec-secrets"
  role = aws_iam_role.task_exec.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = ["secretsmanager:GetSecretValue"]
      Resource = concat(
        [for s in aws_secretsmanager_secret.gateway : s.arn],
        [for s in aws_secretsmanager_secret.dashboard : s.arn],
        [for s in aws_secretsmanager_secret.model_hub : s.arn],
        [for s in aws_secretsmanager_secret.economics : s.arn],
        [for s in aws_secretsmanager_secret.action_item_engine : s.arn],
        [for s in aws_secretsmanager_secret.control_plane : s.arn],
      )
    }]
  })

  # Avoid an empty Resource list (invalid IAM policy) when no secrets are set.
  count = (
    length(var.gateway_secrets) + length(var.dashboard_secrets) + length(var.model_hub_secrets) +
    length(var.economics_secrets) + length(var.action_item_engine_secrets) + length(var.control_plane_secrets)
  ) > 0 ? 1 : 0
}

# ── Cloud Map (internal service discovery — opa/economics/action_item_engine/
# control_plane are all internal-only, no ALB) ──────────────────────────────
resource "aws_service_discovery_private_dns_namespace" "internal" {
  name = "${var.name_prefix}.local"
  vpc  = var.vpc_id
  tags = var.tags
}

resource "aws_service_discovery_service" "opa" {
  name = "opa"
  tags = var.tags

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.internal.id
    dns_records {
      ttl  = 10
      type = "A"
    }
  }
}

resource "aws_service_discovery_service" "economics" {
  name = "economics"
  tags = var.tags

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.internal.id
    dns_records {
      ttl  = 10
      type = "A"
    }
  }
}

resource "aws_service_discovery_service" "action_item_engine" {
  name = "action-item-engine"
  tags = var.tags

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.internal.id
    dns_records {
      ttl  = 10
      type = "A"
    }
  }
}

resource "aws_service_discovery_service" "control_plane" {
  name = "control-plane"
  tags = var.tags

  dns_config {
    namespace_id = aws_service_discovery_private_dns_namespace.internal.id
    dns_records {
      ttl  = 10
      type = "A"
    }
  }
}

# ── Task definitions ─────────────────────────────────────────────────────
resource "aws_ecs_task_definition" "gateway" {
  family                   = "${var.name_prefix}-gateway"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.gateway.cpu
  memory                   = local.cpu_mem.gateway.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name      = "gateway"
    image     = "${var.ecr_repository_url}/${var.gateway_image}"
    essential = true
    portMappings = [{ containerPort = var.gateway_target_port, protocol = "tcp" }]
    environment = [for k, v in var.gateway_env : { name = k, value = v }]
    secrets = [
      for k in nonsensitive(toset(keys(var.gateway_secrets))) : {
        name      = replace(upper(k), "-", "_")
        valueFrom = aws_secretsmanager_secret.gateway[k].arn
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["gateway"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "gateway"
      }
    }
  }])
}

resource "aws_ecs_task_definition" "opa" {
  family                   = "${var.name_prefix}-opa"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.opa.cpu
  memory                   = local.cpu_mem.opa.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name         = "opa"
    image        = var.opa_image
    essential    = true
    command      = ["/opa", "run", "--server", "--addr=0.0.0.0:${var.opa_target_port}"]
    portMappings = [{ containerPort = var.opa_target_port, protocol = "tcp" }]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["opa"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "opa"
      }
    }
  }])
}

resource "aws_ecs_task_definition" "model_hub" {
  family                   = "${var.name_prefix}-model-hub"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.model_hub.cpu
  memory                   = local.cpu_mem.model_hub.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name         = "model-hub"
    image        = "${var.ecr_repository_url}/${var.model_hub_image}"
    essential    = true
    portMappings = [{ containerPort = var.model_hub_target_port, protocol = "tcp" }]
    environment  = [for k, v in var.model_hub_env : { name = k, value = v }]
    secrets = [
      for k in nonsensitive(toset(keys(var.model_hub_secrets))) : {
        name      = replace(upper(k), "-", "_")
        valueFrom = aws_secretsmanager_secret.model_hub[k].arn
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["model-hub"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "model-hub"
      }
    }
  }])
}

resource "aws_ecs_task_definition" "dashboard" {
  family                   = "${var.name_prefix}-dashboard"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.dashboard.cpu
  memory                   = local.cpu_mem.dashboard.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name      = "dashboard"
    image     = "${var.ecr_repository_url}/${var.dashboard_image}"
    essential = true
    portMappings = [{ containerPort = var.dashboard_target_port, protocol = "tcp" }]
    environment  = [for k, v in local.dashboard_plain_env : { name = k, value = v }]
    secrets = [
      for k in nonsensitive(toset(keys(var.dashboard_secrets))) : {
        name      = upper(replace(k, "-", "_"))
        valueFrom = aws_secretsmanager_secret.dashboard[k].arn
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["dashboard"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "dashboard"
      }
    }
  }])
}

resource "aws_ecs_task_definition" "economics" {
  family                   = "${var.name_prefix}-economics"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.economics.cpu
  memory                   = local.cpu_mem.economics.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name      = "economics"
    image     = "${var.ecr_repository_url}/${var.economics_image}"
    essential = true
    portMappings = [{ containerPort = var.economics_target_port, protocol = "tcp" }]
    environment  = [for k, v in var.economics_env : { name = k, value = v }]
    secrets = [
      for k in nonsensitive(toset(keys(var.economics_secrets))) : {
        name      = replace(upper(k), "-", "_")
        valueFrom = aws_secretsmanager_secret.economics[k].arn
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["economics"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "economics"
      }
    }
  }])
}

# No healthCheck block: action_item_engine exposes no /health route
# (confirmed from source) — an HTTP health check here would probe a
# non-existent endpoint and flap the task. Same pattern as opa (also has
# none).
resource "aws_ecs_task_definition" "action_item_engine" {
  family                   = "${var.name_prefix}-action-item-engine"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.action_item_engine.cpu
  memory                   = local.cpu_mem.action_item_engine.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name      = "action-item-engine"
    image     = "${var.ecr_repository_url}/${var.action_item_engine_image}"
    essential = true
    portMappings = [{ containerPort = var.action_item_engine_target_port, protocol = "tcp" }]
    environment  = [for k, v in local.action_item_engine_plain_env : { name = k, value = v }]
    secrets = [
      for k in nonsensitive(toset(keys(var.action_item_engine_secrets))) : {
        name      = replace(upper(k), "-", "_")
        valueFrom = aws_secretsmanager_secret.action_item_engine[k].arn
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["action-item-engine"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "action-item-engine"
      }
    }
  }])
}

resource "aws_ecs_task_definition" "control_plane" {
  family                   = "${var.name_prefix}-control-plane"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cpu_mem.control_plane.cpu
  memory                   = local.cpu_mem.control_plane.memory
  execution_role_arn       = aws_iam_role.task_exec.arn
  tags                     = var.tags

  container_definitions = jsonencode([{
    name      = "control-plane"
    image     = "${var.ecr_repository_url}/${var.control_plane_image}"
    essential = true
    portMappings = [{ containerPort = var.control_plane_target_port, protocol = "tcp" }]
    environment  = [for k, v in var.control_plane_env : { name = k, value = v }]
    secrets = [
      for k in nonsensitive(toset(keys(var.control_plane_secrets))) : {
        name      = replace(upper(k), "-", "_")
        valueFrom = aws_secretsmanager_secret.control_plane[k].arn
      }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["control-plane"].name
        "awslogs-region"        = data.aws_region.current.name
        "awslogs-stream-prefix" = "control-plane"
      }
    }
  }])
}

# ── ALBs (gateway, model-hub, dashboard — each externally reachable) ───────
resource "aws_lb" "gateway" {
  name               = "alb-${var.name_prefix}-gw"
  internal           = false
  load_balancer_type = "application"
  subnets            = var.public_subnet_ids
  security_groups    = [var.alb_security_group_id]
  tags               = var.tags
}
resource "aws_lb_target_group" "gateway" {
  name        = "tg-${var.name_prefix}-gw"
  port        = var.gateway_target_port
  protocol    = "HTTP"
  vpc_id      = var.vpc_id
  target_type = "ip"
  tags        = var.tags
  health_check {
    path    = "/health"
    matcher = "200-399"
  }
}
resource "aws_lb_listener" "gateway" {
  load_balancer_arn = aws_lb.gateway.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.gateway.arn
  }
}

resource "aws_lb" "model_hub" {
  name               = "alb-${var.name_prefix}-mh"
  internal           = false
  load_balancer_type = "application"
  subnets            = var.public_subnet_ids
  security_groups    = [var.alb_security_group_id]
  tags               = var.tags
}
resource "aws_lb_target_group" "model_hub" {
  name        = "tg-${var.name_prefix}-mh"
  port        = var.model_hub_target_port
  protocol    = "HTTP"
  vpc_id      = var.vpc_id
  target_type = "ip"
  tags        = var.tags
  health_check {
    path    = "/"
    matcher = "200-399"
  }
}
resource "aws_lb_listener" "model_hub" {
  load_balancer_arn = aws_lb.model_hub.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.model_hub.arn
  }
}

resource "aws_lb" "dashboard" {
  name               = "alb-${var.name_prefix}-dash"
  internal           = false
  load_balancer_type = "application"
  subnets            = var.public_subnet_ids
  security_groups    = [var.alb_security_group_id]
  tags               = var.tags
}
resource "aws_lb_target_group" "dashboard" {
  name        = "tg-${var.name_prefix}-dash"
  port        = var.dashboard_target_port
  protocol    = "HTTP"
  vpc_id      = var.vpc_id
  target_type = "ip"
  tags        = var.tags
  health_check {
    path    = "/"
    matcher = "200-399"
  }
}
resource "aws_lb_listener" "dashboard" {
  load_balancer_arn = aws_lb.dashboard.arn
  port              = 80
  protocol          = "HTTP"
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.dashboard.arn
  }
}

# ── WAFv2 — now fronts the dashboard ALB, the sole public entrypoint now that
# the VM (and its VM-fronting ALB, formerly in ../ingress) is gone. Moved
# (not duplicated) from the deleted modules/ingress. Mirrors the Azure App
# Gateway WAF policy.
resource "aws_wafv2_web_acl" "dashboard" {
  name        = "waf-${var.name_prefix}-dash"
  description = "OWASP managed rules, with LLM free-text arg names excluded (prompt/priorOutputs/messages/content) — mirrors the Azure App Gateway WAF policy. Fronts the dashboard ALB (the public entrypoint; there is no VM to front anymore)."
  scope       = "REGIONAL"
  tags        = var.tags

  default_action {
    allow {}
  }

  rule {
    name     = "aws-managed-common"
    priority = 1
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        name        = "AWSManagedRulesCommonRuleSet"
        vendor_name = "AWS"

        rule_action_override {
          name = "SizeRestrictions_BODY"
          action_to_use {
            allow {}
          }
        }
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "aws-managed-common"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "waf-${var.name_prefix}-dash"
    sampled_requests_enabled   = true
  }
}

resource "aws_wafv2_web_acl_association" "dashboard" {
  resource_arn = aws_lb.dashboard.arn
  web_acl_arn  = aws_wafv2_web_acl.dashboard.arn
}

# ── ECS services ─────────────────────────────────────────────────────────
resource "aws_ecs_service" "gateway" {
  name            = "${var.name_prefix}-gateway"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.gateway.arn
  desired_count   = var.scale["gateway"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.gateway.arn
    container_name   = "gateway"
    container_port   = var.gateway_target_port
  }

  depends_on = [aws_lb_listener.gateway]
}

resource "aws_ecs_service" "opa" {
  name            = "${var.name_prefix}-opa"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.opa.arn
  desired_count   = var.scale["opa"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  service_registries {
    registry_arn = aws_service_discovery_service.opa.arn
  }
}

resource "aws_ecs_service" "model_hub" {
  name            = "${var.name_prefix}-model-hub"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.model_hub.arn
  desired_count   = var.scale["model_hub"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.model_hub.arn
    container_name   = "model-hub"
    container_port   = var.model_hub_target_port
  }

  depends_on = [aws_lb_listener.model_hub]
}

resource "aws_ecs_service" "dashboard" {
  name            = "${var.name_prefix}-dashboard"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.dashboard.arn
  desired_count   = var.scale["dashboard"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.dashboard.arn
    container_name   = "dashboard"
    container_port   = var.dashboard_target_port
  }

  depends_on = [aws_lb_listener.dashboard]
}

resource "aws_ecs_service" "economics" {
  name            = "${var.name_prefix}-economics"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.economics.arn
  desired_count   = var.scale["economics"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  service_registries {
    registry_arn = aws_service_discovery_service.economics.arn
  }
}

resource "aws_ecs_service" "action_item_engine" {
  name            = "${var.name_prefix}-action-item-engine"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.action_item_engine.arn
  desired_count   = var.scale["action_item_engine"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  service_registries {
    registry_arn = aws_service_discovery_service.action_item_engine.arn
  }
}

resource "aws_ecs_service" "control_plane" {
  name            = "${var.name_prefix}-control-plane"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.control_plane.arn
  desired_count   = var.scale["control_plane"].min
  launch_type     = "FARGATE"
  tags            = var.tags

  network_configuration {
    subnets          = [var.containers_subnet_id]
    security_groups  = [var.containers_security_group_id]
    assign_public_ip = false
  }

  service_registries {
    registry_arn = aws_service_discovery_service.control_plane.arn
  }
}

# ── Autoscaling (min/max task count via CPU target tracking) ──────────────
# for_each only creates a scaling target for services whose max > min — this
# naturally excludes action_item_engine and control_plane at their pinned
# min=max=1 default (see module header comment for why).
resource "aws_appautoscaling_target" "svc" {
  for_each           = { for k, v in var.scale : k => v if v.max > v.min }
  max_capacity       = each.value.max
  min_capacity       = each.value.min
  resource_id        = "service/${aws_ecs_cluster.main.name}/${var.name_prefix}-${replace(each.key, "_", "-")}"
  scalable_dimension = "ecs:service:DesiredCount"
  service_namespace  = "ecs"

  depends_on = [
    aws_ecs_service.gateway,
    aws_ecs_service.opa,
    aws_ecs_service.model_hub,
    aws_ecs_service.dashboard,
    aws_ecs_service.economics,
    aws_ecs_service.action_item_engine,
    aws_ecs_service.control_plane,
  ]
}

resource "aws_appautoscaling_policy" "cpu" {
  for_each           = aws_appautoscaling_target.svc
  name               = "${var.name_prefix}-${each.key}-cpu-scaling"
  policy_type        = "TargetTrackingScaling"
  resource_id        = each.value.resource_id
  scalable_dimension = each.value.scalable_dimension
  service_namespace  = each.value.service_namespace

  target_tracking_scaling_policy_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
    target_value = 70
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "gateway_fqdn" {
  value = "http://${aws_lb.gateway.dns_name}"
}
output "model_hub_fqdn" {
  value = "http://${aws_lb.model_hub.dns_name}"
}
output "dashboard_fqdn" {
  value = "http://${aws_lb.dashboard.dns_name}"
}
output "opa_internal_url" {
  value = "http://opa.${var.name_prefix}.local:${var.opa_target_port}"
}
output "economics_internal_url" {
  value = local.economics_internal_url
}
output "action_item_engine_internal_url" {
  value = local.action_item_engine_internal_url
}
output "control_plane_internal_url" {
  value = local.control_plane_internal_url
}
output "cluster_name" {
  value = aws_ecs_cluster.main.name
}

# Actual ECS service names, keyed the same as var.scale/local.cpu_mem — for
# the cicd module's post_build "force-new-deployment" step to reference
# without re-deriving the naming convention.
output "ecs_service_names" {
  value = {
    gateway             = aws_ecs_service.gateway.name
    opa                 = aws_ecs_service.opa.name
    model_hub           = aws_ecs_service.model_hub.name
    dashboard           = aws_ecs_service.dashboard.name
    economics           = aws_ecs_service.economics.name
    action_item_engine  = aws_ecs_service.action_item_engine.name
    control_plane       = aws_ecs_service.control_plane.name
  }
}
