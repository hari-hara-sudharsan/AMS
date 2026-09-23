# AEP — Terraform (GCP port)

> **STATUS: NOT YET DEPLOYED / NOT VALIDATED (as of 2026-07).** Unlike
> [`../azure/`](../azure/README.md), which was reverse-engineered from a real
> running resource group, there is no live GCP AEP deployment — this is an
> original design matching the Azure module's topology and security posture,
> redesigned this session to drop the backend VM entirely. No Terraform CLI
> was available in the environment that authored this, so nothing here has
> had `terraform validate`/`plan`/`apply` run against it. Run those against a
> real GCP project before using this beyond review.

This project codifies the Agent Economics Platform as GCP Infrastructure as
Code so the whole stack can be **stood up, torn down, and copied** with
`terraform apply` — and so drift is caught by `terraform plan`. See
[`../azure/README.md`](../azure/README.md#ported-to-aws-gcp-and-oci) for the
full cross-cloud resource-equivalents table (note that table predates this
port's VM removal — see "What it provisions" below for the current design).

## What it provisions

**No VM.** Every AEP service is a container image, built and pushed by Cloud
Build (`modules/cicd`), and run entirely on Cloud Run v2 (`modules/containers`)
— 8 services total, 3 of them (economics, action-item-engine, control-plane)
new to this design and internal-only, matching how `opa` was already run.

| Module | Resources | Azure equivalent |
|---|---|---|
| `network` | Custom-mode VPC, 4 subnets (app/containers/func/data — `app`/`func` now vestigial, kept for interface parity), 3 firewall rule sets, Cloud Router + Cloud NAT | `network` |
| `secrets` | Secret Manager secrets, seeded from a map (`app_secrets`, out-of-band use) | `keyvault` |
| `containers` | Cloud Run v2 x 8: gateway/model-hub/dashboard (public ingress) + opa/economics/action-item-engine/control-plane (`INGRESS_TRAFFIC_INTERNAL_ONLY`); Serverless VPC Access connector; per-service min/max instance scaling; a dedicated service account + Secret-Manager-backed secrets per service; Cloud Armor (serverless NEG + backend service + URL map + HTTP proxy + global forwarding rule) fronting the dashboard specifically, in `modules/containers/cloud_armor.tf` | `container_apps` + `appgw` (Cloud Armor half) |
| `cicd` | One `google_cloudbuild_trigger` per buildable service (economics, action_item_engine, control_plane, model_hub, dashboard, gateway — **not** opa, which runs a public upstream image with no Dockerfile here); a shared `google_cloudbuildv2_connection` + `google_cloudbuildv2_repository`; each trigger does an inline `build` (docker build -> tag `:$SHORT_SHA`/`:latest` -> push -> best-effort `gcloud run deploy`) | *(no direct equivalent — Azure/AWS ports don't yet have a CI module either)* |

External (referenced, **not** created): the Artifact Registry
(`artifact_registry_url`) and, optionally, an external Cloud SQL instance
(`postgres_connection_name`).

## Prerequisites

- Terraform >= 1.6, `gcloud` CLI authenticated (`gcloud auth application-default login`)
- IAM permissions to create Cloud Run/Cloud Build/IAM/Secret Manager/Cloud Armor/VPC resources in the target project
- A GitHub PAT (classic, `repo` scope) for `github_pat` — see known gap #1 below
- Cloud Build, Cloud Run, Secret Manager, Artifact Registry, Compute (for Cloud Armor/LB), and VPC Access APIs enabled on the target project

## Usage

```bash
cd deploy/terraform/gcp
cp terraform.tfvars.example terraform.tfvars   # fill in project_id, github_pat, artifact_registry_url

# (recommended) enable remote state:
cp backend.tf.example backend.tf               # edit bucket name

terraform init
terraform plan -out tf.plan
terraform apply tf.plan
```

After the first apply, complete the one-time GitHub App installation (known
gap #1) using the `cicd_github_connection_installation_uri` output, then set
`github_app_installation_id` and re-apply.

## Known gaps (read before relying on this)

1. **The Cloud Build GitHub connection needs a one-time manual step Terraform
   cannot perform.** `google_cloudbuildv2_connection` (in `modules/cicd`) can
   be *created* by Terraform given a GitHub PAT (`github_pat`, used as its
   bootstrap authorizer credential), but the "Google Cloud Build" GitHub App
   still has to be **installed and authorized on the repo's org/user by a
   human, by clicking through a console-provided URL** — there is no API
   Terraform can call to complete that OAuth/App-install handshake. Until
   that's done, `google_cloudbuildv2_repository` and every trigger stay in a
   pending state and none of the 6 triggers will actually fire. Run
   `terraform apply`, read the `cicd_github_connection_installation_uri`
   output, do the console step, note the installation ID GitHub/GCP assigns,
   set `github_app_installation_id`, and re-apply. This is a real, documented
   GCP limitation, not an oversight.
2. **HTTP-only ingress** on the dashboard's Cloud Armor-fronted LB
   (`modules/containers/cloud_armor.tf`) — same known gap the old VM-fronting
   LB carried before it was removed. Add a Google-managed cert + HTTPS proxy
   for prod.
3. **Cloud Build's redeploy step is best-effort.** The final build step runs
   `gcloud run deploy <service> --image ...:$SHORT_SHA`, granted via a
   per-service `roles/run.developer` IAM binding — but a build can succeed at
   push+build while that last step fails (quota, transient API error, wrong
   image digest) with no automatic retry or rollback. Treat this as "images
   are always fresh in Artifact Registry," not "Cloud Run is always on the
   latest build" — verify a deploy landed before assuming it did.
4. **`action_item_engine`'s scale is deliberately pinned to `min=max=1`** in
   `containers_scale`'s default (see root `variables.tf`) because it runs an
   in-process `AsyncIOScheduler` — a second concurrent instance would
   double-run scheduled rules. Do not raise its `max` without first moving
   that scheduling out-of-process.
5. Not validated against a real GCP project (no Terraform CLI available to
   the authoring environment) — brace balance and variable/output wiring
   were checked by hand only.

## Layout

```
deploy/terraform/gcp/
├── versions.tf providers.tf variables.tf data.tf main.tf outputs.tf
├── backend.tf.example terraform.tfvars.example .gitignore README.md
└── modules/{network,secrets,containers,cicd}/
```
