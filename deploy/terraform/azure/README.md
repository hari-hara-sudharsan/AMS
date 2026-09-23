# AEP — Terraform (fully-containerized reference architecture)

> **STATUS: PARKED / not in active use (as of 2026-07).** This is a future-optional
> asset. The live stack is still provisioned by `deploy/infra/main.bicep` +
> `Deploy-AepGateway.ps1` + the VM `deploy.sh` flow — that flow is completely
> unchanged and out of scope for this module.
>
> **This module's framing has changed.** It was originally reverse-engineered
> from the live VM-based `agent-economics` deployment, to replicate that
> deployment's shape. It has since **diverged into a fully-containerized
> reference architecture** — there is no backend VM here anymore, every
> service is a container image, and this module **no longer mirrors the live
> resource group's VM-based shape**. It is now a portable, client-facing
> alternative design, not a 1:1 copy of this org's own live deployment. The
> live deployment itself is unchanged and still documented in the top-level
> architecture docs (`knowledge/concepts/architecture.md`).
>
> **Cloud portability note:** this module is **Azure-only** (`azurerm` provider,
> Container Apps, App Gateway, Key Vault). Separate, independently
> deployable ports live alongside it at [`../aws/`](../aws/README.md),
> [`../gcp/`](../gcp/README.md), and [`../oci/`](../oci/README.md) — each is its
> own root module with its own state, not a flag on this one. See
> [`../README.md`](../README.md) for the cross-cloud map, and the
> Azure→AWS→GCP→OCI equivalents table at the bottom of this file for how each
> resource here maps over.

This project codifies the Agent Economics Platform Azure footprint as Infrastructure
as Code so the whole stack can be **stood up, torn down, and copied** with
`terraform apply` — and so drift is caught by `terraform plan`.

## No-VM redesign (this module only)

Earlier revisions of this module had a backend VM (`modules/vm_backend`) that
cloned the repo and ran docker-compose to **build and run** economics
(:8001), action-item-engine (:8002), and control-plane (:8003) itself — a 4th
service, the compressor (named `model_hub` in `modules/container_apps` —
confirmed correct, not a typo, just a naming holdover), plus
gateway/opa/dashboard, were already pre-built-image Azure Container Apps.

That VM, and the App-Gateway-fronting-VM + `deploy_bridge` Azure Function
that redeployed it via `az vm run-command`, are **gone from this module**.
Every service is now a container image, built by a new `modules/cicd`
(Azure Container Registry Tasks) pipeline and run by `modules/container_apps`
— 8 services, all Container Apps, no VM anywhere in this design.

## What it provisions

| Module | Resources | Notes |
|---|---|---|
| `network` | VNet `10.20.0.0/16`, 5 subnets (appgw/app/pe/func/aca), 3 NSGs, NAT Gateway | `app` and `func` subnets are now unused (no VM, no deploy-bridge Function) — kept for shape stability, see `variables.tf` |
| `keyvault` | Key Vault (RBAC, public-off) + private endpoint + private DNS + seeded secrets | General-purpose secrets store; no longer read by a VM at deploy time |
| `container_apps` | 2 ACA environments + **8** apps: `gateway`, `opa`, `model-hub` (compressor), `dashboard`, `economics`, `action-item-engine`, `control-plane` | economics/action-item-engine/control-plane are new, internal-only (`ingress.external_enabled = false`), same pattern as the existing `opa` app |
| `appgw` | Application Gateway WAF_v2 + OWASP policy + public IP/DNS, **repointed** | Backend pool now targets the dashboard Container App's FQDN (by hostname), not a VM IP — see "WAF decision" below |
| `cicd` | 6 `azurerm_container_registry_task` resources (ACR Tasks) | Builds + pushes economics, action-item-engine, control-plane, model-hub (compressor), dashboard, gateway. `opa` excluded — no Dockerfile in this repo, public upstream image only |

External (referenced, **not** created): the shared ACR `cneplatformacr`
(`rdm-2436`), the managed Postgres `agent-economics-db` (`agentic-com-rg`), and
Langfuse Cloud (SaaS).

## Prerequisites

- Terraform >= 1.6, Azure CLI logged in (`az login`)
- Roles: Contributor on the target RG + `AcrPull` grantable on the ACR
- A GitHub Personal Access Token (repo scope) for `modules/cicd`'s ACR Task
  source triggers (`github_pat_token` — required, no default)

## Usage

```bash
cd deploy/terraform/azure
cp terraform.tfvars.example terraform.tfvars   # fill in github_pat_token + secrets

# (recommended) enable remote state:
cp backend.tf.example backend.tf               # edit storage account name

terraform init
terraform plan -out tf.plan
terraform apply tf.plan
```

### Spin up an isolated copy (the point of this project)

```bash
terraform workspace new dev
terraform apply \
  -var 'resource_group_name=agent-economics-dev' \
  -var 'name_prefix=aepdev' \
  -var 'environment=dev' \
  -var 'frontend_dns_label=aep-dashboard-dev'
```

Everything global-named is prefixed, so a second stack never collides.

## WAF decision (App Gateway repointed, not replaced)

Container Apps' built-in ingress has no direct "attach an Azure WAF policy"
knob the way Application Gateway did for the old VM. The two idiomatic
options were:

1. Front the dashboard with `azurerm_cdn_frontdoor_profile` + a Front Door WAF
   policy (the modern Azure pattern for fronting non-VM / Container Apps
   backends), or
2. Keep the existing, already-reviewed App Gateway WAF_v2 and just repoint
   its backend pool from the VM's IP to the dashboard Container App's public
   HTTPS FQDN (by hostname, not IP).

**Option 2 was chosen** — smallest change surface, reuses a shape that was
already validated on paper, and doesn't require authoring a brand-new Front
Door + WAF resource with no live environment available to test it against.
WAF coverage is **preserved**, not dropped: `modules/appgw`'s backend pool now
uses `fqdns` instead of `ip_addresses`, with
`pick_host_name_from_backend_http_settings = true` over HTTPS:443 so App
Gateway sends the Host header Container Apps' ingress needs to route the
request. See `modules/appgw/main.tf`'s header comment for the full detail.
`enable_app_gateway` keeps this optional — the dashboard is also reachable
directly via `module.container_apps.dashboard_fqdn`.

## CI/CD (ACR Tasks) — what's implemented and what isn't

`modules/cicd` provisions one `azurerm_container_registry_task` per buildable
service (economics, action-item-engine, control-plane, model-hub/compressor,
dashboard, gateway — 6 total). Each task's `docker_step` builds straight from
a git context (`<repo>.git#<branch>:<subfolder>`) and pushes to the ACR
referenced in root `data.tf`; a `source_trigger` rebuilds on every push to
`deploy_branch`.

**Favorably**, ACR Tasks' git-context `source_trigger` authenticates with a
plain GitHub PAT (`github_pat_token`) — there is **no manual browser-based
OAuth handshake step** required, unlike AWS CodeStar Connections (one-time
console "Complete handshake" click) or GCP Cloud Build's GitHub App
installation flow. This whole module is created in one `terraform apply`.

**Known gap, not implemented**: ACR Tasks has no built-in way to also call
`az containerapp update` after a successful build (unlike AWS CodeBuild's
`post_build` phase or GCP Cloud Build's chained build steps). A successful ACR
Task build does **not** automatically roll the corresponding Container App
onto the new image — that's a deliberate follow-up (e.g. an Azure Automation
runbook or a Logic App webhook triggered off ACR's own Event Grid
`ImagePushed` topic), not faked or approximated here.

## Known gaps

1. **No auto-redeploy after a CI build** — see "CI/CD" above.
2. **`app`/`func` subnets are now unused** — no VM, no deploy-bridge Function
   — kept in `subnet_prefixes`' required-keys shape for now rather than
   reworking the network module's key contract in this pass.
3. **`action_item_engine` has no health endpoint** — its Container App relies
   on Container Apps' default TCP startup check, not an HTTP probe. Do not add
   a fake `/health`-based probe expecting a route that doesn't exist in the
   service.
4. `container_apps_scale`'s new `economics`/`action_item_engine`/
   `control_plane` entries are all `{min=1, max=1}` as a first pass —
   `action_item_engine`'s `AsyncIOScheduler` genuinely requires exactly one
   instance; `economics`/`control_plane` are kept at 1/1 purely for
   simplicity/consistency, not because they couldn't scale out.

## Adopting the EXISTING resources (don't rebuild prod)

To bring the already-running prod resources under Terraform instead of recreating
them, import them into state, then run `plan` until the diff is zero:

```bash
terraform import 'azurerm_resource_group.aep' \
  /subscriptions/<sub>/resourceGroups/agent-economics
terraform import 'module.network.azurerm_virtual_network.vnet' \
  /subscriptions/<sub>/resourceGroups/agent-economics/providers/Microsoft.Network/virtualNetworks/vnet-aep-eastus
# ...repeat per resource (see `terraform plan` for addresses)
```

Note: since this module no longer models a VM, importing the live VM-based
resource group as-is will show a large diff (this module would want to
destroy the VM and create the new Container Apps in its place) — this import
path is really only clean for the network/keyvault layers now, not the
compute layer.

## Layout

```
deploy/terraform/azure/
├── versions.tf providers.tf variables.tf data.tf main.tf outputs.tf
├── backend.tf.example terraform.tfvars.example .gitignore README.md
└── modules/{network,keyvault,appgw,container_apps,cicd}/
```

## Ported to AWS, GCP, and OCI

The module boundaries here (`network`, `keyvault`, `appgw`, `container_apps`,
`cicd`) are the part that carries over; each other cloud re-authors every
resource block against its own provider (renamed `keyvault`→`secrets`,
`appgw`→`ingress`, `container_apps`→`containers`, `cicd`→`cicd` in the other
three, to stay provider-agnostic — the parallel no-VM redesign is being
applied to all four in this same pass). Equivalents:

| This module (Azure) | AWS | GCP | OCI |
|---|---|---|---|
| VNet + subnets + NSG | VPC + subnets + security groups | VPC + subnetworks + firewall rules | VCN + subnets + network security groups |
| NAT Gateway | NAT Gateway | Cloud NAT | NAT Gateway |
| Key Vault (+ PE) | Secrets Manager | Secret Manager | Vault (KMS) + dynamic groups |
| Container Apps env + 8 apps | ECS Fargate + ALB | Cloud Run v2 + Serverless VPC Connector | Container Instances (no min/max autoscaling — accepted gap) |
| Application Gateway WAF_v2 (repointed to Container App FQDN) | ALB + AWS WAF v2 | External HTTPS LB + Cloud Armor | Load Balancer + OCI WAF |
| ACR Tasks (build + push, 6 services) | CodeBuild + ECR (needs CodeStar Connections OAuth handshake) | Cloud Build + Artifact Registry (needs GitHub App install) | OCI DevOps Build (or OCIR + external CI) |
| Azure Container Registry (ref) | ECR | Artifact Registry | OCIR |
| Postgres Flexible Server (ref) | RDS / Aurora Postgres | Cloud SQL for Postgres | OCI Database (or ref an external Postgres) |
| Managed identity + RBAC | IAM roles / instance profiles | Service accounts + IAM | Instance principals + dynamic-group IAM policies |

See [`../aws/README.md`](../aws/README.md), [`../gcp/README.md`](../gcp/README.md),
and [`../oci/README.md`](../oci/README.md) for each port's own prerequisites,
usage, and honestly-documented gaps — none of the three has been applied
against a real account/project/tenancy yet (no Terraform CLI was available in
the environment that authored them either; they're unvalidated, same as this
Azure module's own PARKED status above).
