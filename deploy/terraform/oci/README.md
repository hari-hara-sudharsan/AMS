# AEP — Terraform (OCI port)

> **STATUS: NOT YET DEPLOYED / NOT VALIDATED (as of 2026-07).** Unlike
> [`../azure/`](../azure/README.md), which was reverse-engineered from a real
> running resource group, there is no live OCI AEP deployment — this is an
> original design matching the Azure module's security posture (topology now
> diverges — see below). No Terraform CLI was available in the environment
> that authored this, so nothing here has had `terraform validate`/`plan`/
> `apply` run against it. Run those against a real OCI tenancy before using
> this beyond review. This is the least-battle-tested of the four ports —
> read every item below.

This project codifies the Agent Economics Platform as OCI Infrastructure as
Code so the whole stack can be **stood up, torn down, and copied** with
`terraform apply` — and so drift is caught by `terraform plan`. See
[`../azure/README.md`](../azure/README.md#ported-to-aws-gcp-and-oci) for the
full cross-cloud resource-equivalents table (note: that table predates this
port's VM removal — see the REDESIGN note below).

## REDESIGN (this session): no VM, ALL 8 services as Container Instances

The original design ran a backend Compute instance (VM) that cloned the repo
and used docker-compose to **build** and run 3 of AEP's Python services
(economics :8001, action-item-engine :8002, control-plane :8003) on-box,
alongside gateway/opa/model-hub/dashboard already running as pre-built-image
OCI Container Instances. That VM (`modules/vm_backend`), its fronting
Load Balancer + WAF (`modules/ingress`), and the push-webhook Function that
redeployed it (`deploy/functions/deploy-bridge-oci/`) are all **DELETED** —
there is no VM anywhere in this design now.

All 8 services are pre-built container images run as OCI Container
Instances. Images are built and pushed to OCIR by a new `cicd` module (OCI
DevOps Build Pipelines) instead of on a VM. WAF protection, previously on the
VM-fronting Load Balancer, now sits on the containers module's own shared
Load Balancer.

## What it provisions

| Module | Resources | Azure equivalent |
|---|---|---|
| `network` | VCN `10.50.0.0/16`, 5 REGIONAL subnets (lb/app/containers/func/data — app/func are now unused reservations, kept to avoid a disruptive renumbering), 3 network security groups, NAT Gateway | `network` |
| `secrets` | Vault (KMS) + a key + secrets, seeded from a map (now also seeds the GitHub PAT for the `cicd` module) | `keyvault` |
| `containers` | **8** Container Instances — gateway, opa, model_hub (compressor), dashboard, economics, action_item_engine, control_plane — the 3 Python services are new here, previously VM-built. gateway/model_hub/dashboard sit behind ONE shared Load Balancer (3 listeners) now also fronted by an `oci_waf_web_app_firewall`/`_policy` pair (ported from the deleted `modules/ingress`, which used to front the VM instead). opa/economics/action_item_engine/control_plane are internal-only, reached by private VNIC IP, no LB | `container_apps` |
| `cicd` | ONE `oci_devops_project` + ONE `oci_devops_connection` (GITHUB_ACCESS_TOKEN) + 6 `oci_devops_build_pipeline`/`_stage`/`_trigger` sets (economics, action_item_engine, control_plane, model_hub/compressor, dashboard, gateway) building+pushing to OCIR on push to `var.deploy_branch`. **opa is excluded** — no Dockerfile in this repo (public upstream image only) | *(no direct Azure equivalent — Azure's port has no CI module either; this is new to the OCI port)* |

External (referenced, **not** created): the OCIR registry
(`ocir_repository_url`) and, optionally, an external Postgres connection
string (`postgres_connection_string`).

**Deleted, not replaced:** `modules/vm_backend` (Compute instance),
`modules/ingress` (VM-fronting LB+WAF), `modules/deploy_bridge` (Function +
API Gateway push-webhook dispatching Instance Agent Commands against the
VM), `deploy/functions/deploy-bridge-oci/` (the function's source) — all
existed solely to build/run/redeploy the now-gone VM.

## Prerequisites

- Terraform >= 1.6, OCI CLI configured (`oci setup config`)
- IAM permissions to create VCN/Container-Instances/DevOps/Vault/LB/WAF
  resources in the target compartment
- A GitHub Personal Access Token with read access to this repo (`github_pat`)
  — the `cicd` module seeds it to Vault and wires it into the GitHub
  connection; see "GitHub connection" below
- Pre-pushed images in OCIR for first apply (the `cicd` module's pipelines
  need at least one manual/CI-triggered run before the `containers` module's
  Container Instances can pull anything — there's no bootstrap ordering
  between "build the image" and "run the image" in Terraform itself)

## Usage

```bash
cd deploy/terraform/oci
cp terraform.tfvars.example terraform.tfvars   # fill in tenancy/compartment OCIDs, github_pat, ocir_repository_url

# (recommended) enable remote state:
cp backend.tf.example backend.tf               # edit bucket/namespace

terraform init
terraform plan -out tf.plan
terraform apply tf.plan
```

## GitHub connection — genuinely easier than AWS/GCP here

OCI's GitHub connection (`oci_devops_connection`, `connection_type =
GITHUB_ACCESS_TOKEN`) is created **entirely by Terraform**, authenticating
via a stored Personal Access Token (`var.github_pat`, seeded to Vault by the
root module and referenced by the `cicd` module only via its secret OCID —
confirmed against the OCI Terraform provider docs that `access_token` takes
a secret OCID, not the raw token). There is **no manual browser-based
authorization step** the way AWS CodeStar Connections requires ("complete
the handshake in the AWS console") or GCP Cloud Build's GitHub App
installation requires. This is a genuinely simpler story than either of
those two clouds — worth calling out plainly since most of this port's other
gaps compare unfavorably to AWS/GCP.

## Known gaps (read before relying on this — this port has the most)

1. **No native min/max autoscaling for Container Instances.** `containers_scale`
   is accepted for interface parity with the other 3 ports but has zero
   effect — exactly one instance per app is always created. Revisit with OKE
   (Kubernetes) if real autoscaling becomes a requirement.
2. **No secret-reference env injection for Container Instances.**
   `gateway_secrets`/`dashboard_secrets`/`economics_env`/
   `action_item_engine_env`/`control_plane_env` are all injected as **plain**
   `environment_variables` (visible in Terraform state and the OCI console)
   — OCI Container Instances have no `valueFrom`/`secret_key_ref` equivalent
   the way ECS/Cloud Run do. Do not treat this as more secure than it is.
3. **The Instance Agent Command IAM policy verb is unverified** — this gap
   is now MOOT, not fixed: it belonged to the deleted `modules/deploy_bridge`
   (which dispatched commands against the now-gone VM) and no longer exists
   in this design.
4. **`oci_devops_*` resource shapes** (project/connection/build_pipeline/
   build_pipeline_stage/trigger, in the new `cicd` module) were checked
   against the OCI Terraform provider docs this session but **not** against
   a live pipeline run — no OCI tenancy or Terraform CLI was available.
   Expect to iterate on `modules/cicd/main.tf`, particularly:
   `var.build_runner_image`'s exact accepted value, whether OCIR `docker
   push` from a build runner needs an explicit `docker login` step beyond
   what each `deploy/ci/oci/<service>/build_spec.yaml` assumes, and the
   `include`/`exclude` `file_filter` shape on `oci_devops_trigger`.
5. **The `oci_waf_web_app_firewall`/`oci_waf_web_app_firewall_policy`
   resource shapes** (a newer OCI service) were used per prior research over
   the legacy `oci_waas_waas_policy`, but the exact required
   `request_protection`/rule-set configuration was not validated against a
   live policy — expect to iterate on `modules/containers`'s WAF block (now
   fronting the shared containers Load Balancer, moved there from the
   deleted `modules/ingress`, which used to front the VM instead).
6. **HTTP-only ingress** on the containers Load Balancer, same known gap as
   the Azure App Gateway. Add a certificate + HTTPS listener for prod.
7. **No bootstrap ordering between "build" and "run."** The `cicd` module's
   pipelines and the `containers` module's Container Instances are
   independent Terraform resources — nothing in this stack blocks
   `containers` from being applied before an image actually exists at the
   tag it references. Run (or manually trigger) each `cicd` build pipeline
   at least once before the first `containers` apply, same as the original
   design already required for `gateway_image`/`model_hub_image`/
   `dashboard_image`.
8. Not validated against a real OCI tenancy (no Terraform CLI available to
   the authoring environment) — this port carries the most unverified
   resource shapes of the four; budget real testing time before relying on
   it.

## Layout

```
deploy/terraform/oci/
├── versions.tf providers.tf variables.tf data.tf main.tf outputs.tf
├── backend.tf.example terraform.tfvars.example .gitignore README.md
└── modules/{network,secrets,containers,cicd}/

deploy/ci/oci/
└── {economics,action-item-engine,control-plane,compressor,dashboard,gateway}/build_spec.yaml
```
