# AEP — Terraform (AWS port)

> **STATUS: NOT YET DEPLOYED / NOT VALIDATED (as of 2026-07).** Unlike
> [`../azure/`](../azure/README.md), which was reverse-engineered from a real
> running resource group, there is no live AWS AEP deployment — this is an
> original design matching the Azure module's topology and security posture.
> No Terraform CLI was available in the environment that authored this, so
> nothing here has had `terraform validate`/`plan`/`apply` run against it.
> Run those against a real AWS account before using this beyond review.

This project codifies the Agent Economics Platform as AWS Infrastructure as
Code so the whole stack can be **stood up, torn down, and copied** with
`terraform apply` — and so drift is caught by `terraform plan`. See
[`../azure/README.md`](../azure/README.md#ported-to-aws-gcp-and-oci) for the
full cross-cloud resource-equivalents table.

## History — no backend VM anymore

An earlier pass of this module provisioned a backend EC2 VM
(`modules/vm_backend`) that cloned the repo and **built and ran** economics,
action-item-engine, and control-plane itself via `docker-compose`, fronted by
its own ALB+WAF (`modules/ingress`), redeployed by a push-webhook Lambda
(`modules/deploy_bridge` + `deploy/functions/deploy-bridge-aws`) that ran
`deploy.sh` on the VM over SSM Run Command. All of that has been **deleted**.
Every AEP service — including economics/action-item-engine/control-plane — is
now a pre-built container image run by ECS Fargate, and a new `cicd` module
(AWS CodeBuild) builds each service's own Dockerfile and pushes it to ECR,
replacing the on-box build. There is nothing left to SSH or SSM into.

## What it provisions

| Module | Resources | Azure equivalent |
|---|---|---|
| `network` | VPC `10.30.0.0/16`, 5 subnets (2 public for the ALBs + app/containers/func/data — `app`/`func` are now unused reservations, see `variables.tf`'s `subnet_cidrs` comment), 3 security groups, NAT Gateway | `network` |
| `secrets` | Secrets Manager secrets, seeded from a map (general-purpose, out-of-band) | `keyvault` |
| `containers` | ECS Fargate cluster + **7 services**: gateway/opa/model-hub(compressor)/dashboard/**economics/action-item-engine/control-plane**. gateway/model-hub/dashboard get their own ALB (HTTP-only); opa/economics/action-item-engine/control-plane are internal-only, reached via Cloud Map private DNS (`<service>.<name_prefix>.local:<port>`). The dashboard ALB now also carries the WAFv2 web ACL (moved from the deleted `ingress` module — it's the sole public entrypoint). CPU-based autoscaling for services whose `max > min` (action_item_engine and control_plane are pinned to `min=max=1`, see below) | `container_apps` |
| `cicd` | 6 `aws_codebuild_project`s (one per buildable service — opa is a public upstream image, not built here), a **shared** `aws_codestarconnections_connection`, and one `aws_codebuild_webhook` per project (PUSH + path-filtered to that service's own directory) | *(no direct Azure equivalent — Azure port still deploys via the push-webhook Function + VM)* |

External (referenced, **not** created): the ECR registry (`ecr_repository_url`)
and, optionally, an external Postgres endpoint (`postgres_endpoint`).

### Why `action_item_engine` and `control_plane` are pinned to 1 instance

- `action_item_engine`'s scheduler (`AsyncIOScheduler`) is process-local — its
  own Dockerfile CMD already runs `--workers 1` for the same reason. Running
  N ECS task instances would fire every scheduled rule N times per cycle.
- `control_plane`'s Dockerfile CMD runs `alembic upgrade head` on **every**
  container start. Concurrent instances migrating simultaneously would race.

`containers_scale`'s default sets both to `{ min = 1, max = 1 }` — do not
raise past `max = 1` for either without addressing the underlying constraint
first.

## Prerequisites

- Terraform >= 1.6, AWS CLI configured (`aws configure` / SSO)
- IAM permissions to create VPC/ECS/CodeBuild/IAM/Secrets Manager/WAFv2/ALB/
  CodeStar Connections resources
- An existing ECR registry (this stack does not create ECR repositories —
  see the `cicd` module's known-gap below)

## Usage

```bash
cd deploy/terraform/aws
cp terraform.tfvars.example terraform.tfvars   # fill in ecr_repository_url + *_secrets

# (recommended) enable remote state:
cp backend.tf.example backend.tf               # edit bucket/table names

terraform init
terraform plan -out tf.plan
terraform apply tf.plan
```

**After `apply`, do the one manual step described below** or none of the 6
CodeBuild projects will ever run.

## Known gaps (read before relying on this)

1. **CodeStar Connections REQUIRES a one-time manual authorization click —
   Terraform cannot complete this handshake.** All 6 `cicd` CodeBuild
   projects share one `aws_codestarconnections_connection`, which Terraform
   can only create in `PENDING` status. After `apply`, a human must open the
   AWS Console → **Developer Tools → Settings → Connections**, find the
   connection (named `<name_prefix>-github`), and click **"Update pending
   connection"** to complete the GitHub App OAuth handshake against the
   `CTS-Retail-Intern-25/agent-economics-platform` repo. No build in any of
   the 6 projects will run until that click happens. This is a real,
   documented AWS limitation, not an oversight in this module.
2. **ECR repositories are not created here** — `ecr_repository_url` is a
   registry *host* referenced from outside this stack (see its variable
   description); the individual repo names each service pushes to (e.g.
   `aep/economics`, derived from each `*_image` variable's `repo:tag` prefix)
   are assumed to already exist. The `cicd` module's CodeBuild IAM role is
   consequently scoped to `Resource = "*"` for ECR push actions rather than
   specific repo ARNs — tighten this if/when repo creation is brought into
   this Terraform.
3. **HTTP-only ingress** — the 3 externally-reachable ALBs (gateway,
   model-hub, dashboard) are HTTP-only, same known gap as the Azure App
   Gateway. Add an ACM cert + HTTPS listener for prod.
4. **Single-AZ compute, multi-AZ only for the ALBs** — matches the Azure
   port's original single-instance topology (no HA); AWS ALBs simply require
   ≥2 AZs to provision at all, which is why `public_subnet_cidrs` has 2
   entries while every other subnet has 1.
5. **`app` and `func` subnets are now unused reservations** — they existed
   for the deleted backend VM and deploy-bridge Lambda respectively.
   `subnet_cidrs` still requires both keys (kept for CIDR-layout stability
   rather than reshuffling the network module for this pass) but nothing is
   provisioned into either subnet today.
6. **CodeBuild's `force-new-deployment` post_build step is best-effort
   (`|| true`)** — if it fails, the image is still pushed to ECR
   successfully; the ECS service simply won't pick it up until its next
   natural task cycle or a manual `aws ecs update-service --force-new-deployment`.
7. Not validated against a real AWS account (no Terraform CLI available to
   the authoring environment).

## Layout

```
deploy/terraform/aws/
├── versions.tf providers.tf variables.tf data.tf main.tf outputs.tf
├── backend.tf.example terraform.tfvars.example .gitignore README.md
└── modules/{network,secrets,containers,cicd}/
```
