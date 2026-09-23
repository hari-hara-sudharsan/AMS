# AEP — Terraform (multi-cloud)

Four independently deployable ports of the same Agent Economics Platform
stack, one per cloud. Each is its **own root module with its own state** —
there is no cross-cloud switch; you pick the folder for the target cloud and
run Terraform inside it.

| Cloud | Path | Status |
|---|---|---|
| Azure | [`azure/`](azure/README.md) | **PARKED** — originally reverse-engineered from the live `agent-economics` resource group, this module has since diverged into a fully-containerized reference architecture (no VM, 8 services all as Container Apps, an ACR-Tasks CI/CD module) and no longer mirrors the live resource group's VM-based shape. It is not what actually provisions prod today (`deploy/infra/main.bicep` + `Deploy-AepGateway.ps1` + the VM `deploy.sh` flow still is, and is unaffected by this module's changes). Kept validated-on-paper and on the shelf. |
| AWS | [`aws/`](aws/README.md) | **NOT YET DEPLOYED / NOT VALIDATED** — original design, not reverse-engineered from anything live (there is no AWS AEP deployment). |
| GCP | [`gcp/`](gcp/README.md) | **NOT YET DEPLOYED / NOT VALIDATED** — same caveat. Its deploy-bridge is the weakest-ported piece; see its README. |
| OCI | [`oci/`](oci/README.md) | **NOT YET DEPLOYED / NOT VALIDATED** — same caveat. Its Container Instances module has no min/max autoscaling (accepted gap); see its README. |

## Why four separate roots, not one with a `cloud` variable

Each cloud's resource model is genuinely different (VNet vs. VPC vs. VCN,
Container Apps vs. ECS Fargate vs. Cloud Run vs. Container Instances, etc.) —
Terraform doesn't support conditionally-instantiated *providers* well, so a
single-root "switch" would be fragile glue rather than a real abstraction.
Instead, all four roots share the same **shape** (`versions.tf providers.tf
variables.tf data.tf main.tf outputs.tf` + a `modules/` folder) and, as far as
each provider's model allows, the same **variable names** (`name_prefix`,
`environment`, image variables, `*_scale`, secret maps) — so operating any one
of them feels the same, without pretending the underlying infrastructure is.

The Azure port has moved to a fully-containerized, no-VM design:
`modules/{network,keyvault,appgw,container_apps,cicd}/` — no `vm_backend` or
`deploy_bridge` module anymore (see [`azure/README.md`](azure/README.md) for
the full rationale). The same no-VM redesign is intended for the AWS/GCP/OCI
ports as a parallel effort; check each port's own README for whether it has
been applied there yet before assuming its module list matches.

## Cross-cloud resource-equivalents map

See the table at the bottom of [`azure/README.md`](azure/README.md#ported-to-aws-gcp-and-oci)
— it's maintained in one place to avoid drift between four READMEs.

## Common caveats across all four

- **None of these have been run** in this environment — no Terraform CLI was
  available, so nothing here has had `terraform validate`/`plan`/`apply` run
  against it. Verification so far is manual read-through only (balanced
  blocks, consistent root→module variable wiring). Run `terraform init &&
  terraform validate` (and ideally `plan` against a real
  subscription/account/project/tenancy) before using any of these beyond
  review.
- Each cloud's README documents its own known gaps plainly (parked status,
  unported pieces, capability gaps) rather than presenting untested code as
  finished.
