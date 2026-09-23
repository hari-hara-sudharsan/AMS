###############################################################################
# Cloud Armor for the dashboard — Cloud Run v2 has no classic
# backend_service/security_policy of its own (that concept belonged to the
# now-removed VM's global LB, see ../../modules/ingress in git history /
# ../../README.md). The idiomatic way to put Cloud Armor in front of a Cloud
# Run service is: serverless NEG -> backend service (security_policy set
# here) -> URL map -> target HTTP proxy -> global forwarding rule. This mirrors
# the Azure App Gateway WAF policy's intent, now aimed at the dashboard's
# Cloud Run service instead of a VM.
#
# HTTP-only for the first pass — same known gap the old VM-fronting ingress
# module carried; add a Google-managed cert + HTTPS proxy for prod.
###############################################################################

resource "google_compute_region_network_endpoint_group" "dashboard" {
  name                  = "neg-${var.name_prefix}-dashboard"
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = google_cloud_run_v2_service.dashboard.name
  }
}

resource "google_compute_security_policy" "dashboard" {
  name        = "armor-${var.name_prefix}-dashboard"
  description = "Cloud Armor — OWASP-style preconfigured rules fronting the dashboard Cloud Run service."

  rule {
    action   = "allow"
    priority = "2147483647"
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
    description = "default allow"
  }

  rule {
    action   = "deny(403)"
    priority = 1000
    match {
      expr {
        expression = "evaluatePreconfiguredExpr('sqli-stable') || evaluatePreconfiguredExpr('xss-stable')"
      }
    }
    description = "block common SQLi/XSS patterns"
  }
}

resource "google_compute_backend_service" "dashboard" {
  name                  = "bes-${var.name_prefix}-dashboard"
  protocol              = "HTTP"
  load_balancing_scheme = "EXTERNAL"
  security_policy       = google_compute_security_policy.dashboard.id

  backend {
    group = google_compute_region_network_endpoint_group.dashboard.id
  }
}

resource "google_compute_url_map" "dashboard" {
  name            = "urlmap-${var.name_prefix}-dashboard"
  default_service = google_compute_backend_service.dashboard.id
}

resource "google_compute_target_http_proxy" "dashboard" {
  name    = "proxy-${var.name_prefix}-dashboard"
  url_map = google_compute_url_map.dashboard.id
}

resource "google_compute_global_address" "dashboard" {
  name = "ip-${var.name_prefix}-dashboard"
}

resource "google_compute_global_forwarding_rule" "dashboard" {
  name                  = "fr-${var.name_prefix}-dashboard"
  ip_address            = google_compute_global_address.dashboard.address
  port_range            = "80"
  target                = google_compute_target_http_proxy.dashboard.id
  load_balancing_scheme = "EXTERNAL"
}
