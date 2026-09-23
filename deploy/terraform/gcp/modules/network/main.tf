###############################################################################
# Network core — custom-mode VPC + 4 subnets + 3 firewall rule sets + Cloud
# NAT. Mirrors ../../azure/modules/network's topology (app≈app,
# containers≈aca, func≈func, data≈pe/reserved). No public/appgw subnet — see
# variables.tf's note on the global external LB.
#
# var.tags is accepted for interface consistency with the other 3 ports but
# NOT applied here: google_compute_network/subnetwork/firewall don't support
# labels in the provider version pinned in ../../versions.tf. Labels ARE
# applied on Cloud Run services and Secret Manager secrets (modules/containers,
# modules/secrets).
#
# NOTE: this design has no VM at all (see ../../README.md) — the VM-only
# firewall rules and the "app" subnet they used to protect are unused
# leftovers from the pre-redesign topology. Kept in `subnet_prefixes`'
# required-keys shape for now rather than reworking the module's key
# contract in this pass (same rationale as ../../README.md's known gaps).
###############################################################################

resource "google_compute_network" "main" {
  name                    = "vpc-${var.name_prefix}"
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "app" {
  name          = "snet-app-${var.name_prefix}"
  network       = google_compute_network.main.id
  region        = var.region
  ip_cidr_range = var.subnet_cidrs["app"]
}

resource "google_compute_subnetwork" "containers" {
  name          = "snet-containers-${var.name_prefix}"
  network       = google_compute_network.main.id
  region        = var.region
  ip_cidr_range = var.subnet_cidrs["containers"]
}

resource "google_compute_subnetwork" "func" {
  name          = "snet-func-${var.name_prefix}"
  network       = google_compute_network.main.id
  region        = var.region
  ip_cidr_range = var.subnet_cidrs["func"]
}

resource "google_compute_subnetwork" "data" {
  name          = "snet-data-${var.name_prefix}"
  network       = google_compute_network.main.id
  region        = var.region
  ip_cidr_range = var.subnet_cidrs["data"]
}

# ── Cloud Router + Cloud NAT (stable egress for the app subnet) ────────────
resource "google_compute_router" "main" {
  name    = "router-${var.name_prefix}"
  network = google_compute_network.main.id
  region  = var.region
}

resource "google_compute_router_nat" "main" {
  name                               = "nat-${var.name_prefix}"
  router                             = google_compute_router.main.name
  region                             = var.region
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "LIST_OF_SUBNETWORKS"

  subnetwork {
    name                    = google_compute_subnetwork.app.id
    source_ip_ranges_to_nat = ["ALL_IP_RANGES"]
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "network_id" {
  value = google_compute_network.main.id
}

output "network_self_link" {
  value = google_compute_network.main.self_link
}

output "subnet_ids" {
  value = {
    app        = google_compute_subnetwork.app.id
    containers = google_compute_subnetwork.containers.id
    func       = google_compute_subnetwork.func.id
    data       = google_compute_subnetwork.data.id
  }
}

output "subnet_self_links" {
  value = {
    app        = google_compute_subnetwork.app.self_link
    containers = google_compute_subnetwork.containers.self_link
    func       = google_compute_subnetwork.func.self_link
    data       = google_compute_subnetwork.data.self_link
  }
}

output "subnet_names" {
  value = {
    app        = google_compute_subnetwork.app.name
    containers = google_compute_subnetwork.containers.name
    func       = google_compute_subnetwork.func.name
    data       = google_compute_subnetwork.data.name
  }
}
