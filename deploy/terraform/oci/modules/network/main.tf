###############################################################################
# Network core — VCN + 5 REGIONAL subnets + 3 network security groups + NAT
# Gateway. Mirrors ../../azure/modules/network's topology (lb≈appgw, app≈app,
# containers≈aca, func≈func, data≈pe/reserved). OCI subnets are regional by
# default (not AD-scoped), so — unlike AWS — no multi-AZ subnet split is
# needed for the Load Balancer.
###############################################################################

resource "oci_core_vcn" "main" {
  compartment_id = var.compartment_ocid
  cidr_blocks    = [var.vcn_cidr]
  display_name   = "vcn-${var.name_prefix}"
  freeform_tags  = var.tags
}

resource "oci_core_internet_gateway" "main" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "igw-${var.name_prefix}"
  freeform_tags  = var.tags
}

resource "oci_core_nat_gateway" "main" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "nat-${var.name_prefix}"
  freeform_tags  = var.tags
}

resource "oci_core_route_table" "public" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "rt-public-${var.name_prefix}"
  freeform_tags  = var.tags

  route_rules {
    destination       = "0.0.0.0/0"
    network_entity_id = oci_core_internet_gateway.main.id
  }
}

resource "oci_core_route_table" "private" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "rt-private-${var.name_prefix}"
  freeform_tags  = var.tags

  route_rules {
    destination       = "0.0.0.0/0"
    network_entity_id = oci_core_nat_gateway.main.id
  }
}

# ── Subnets (all regional) ──────────────────────────────────────────────────
resource "oci_core_subnet" "lb" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.subnet_cidrs["lb"]
  display_name               = "snet-lb-${var.name_prefix}"
  route_table_id             = oci_core_route_table.public.id
  prohibit_public_ip_on_vnic = false
  freeform_tags              = var.tags
}

resource "oci_core_subnet" "app" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.subnet_cidrs["app"]
  display_name               = "snet-app-${var.name_prefix}"
  route_table_id             = oci_core_route_table.private.id
  prohibit_public_ip_on_vnic = true
  freeform_tags              = var.tags
}

resource "oci_core_subnet" "containers" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.subnet_cidrs["containers"]
  display_name               = "snet-containers-${var.name_prefix}"
  route_table_id             = oci_core_route_table.private.id
  prohibit_public_ip_on_vnic = true
  freeform_tags              = var.tags
}

resource "oci_core_subnet" "func" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.subnet_cidrs["func"]
  display_name               = "snet-func-${var.name_prefix}"
  route_table_id             = oci_core_route_table.public.id # API Gateway needs public reachability
  prohibit_public_ip_on_vnic = false
  freeform_tags              = var.tags
}

resource "oci_core_subnet" "data" {
  compartment_id             = var.compartment_ocid
  vcn_id                     = oci_core_vcn.main.id
  cidr_block                 = var.subnet_cidrs["data"]
  display_name               = "snet-data-${var.name_prefix}"
  route_table_id             = oci_core_route_table.private.id
  prohibit_public_ip_on_vnic = true
  freeform_tags              = var.tags
}

# ── Network security groups ─────────────────────────────────────────────────
resource "oci_core_network_security_group" "lb" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "nsg-lb-${var.name_prefix}"
  freeform_tags  = var.tags
}
resource "oci_core_network_security_group_security_rule" "lb_ingress_http" {
  network_security_group_id = oci_core_network_security_group.lb.id
  direction                 = "INGRESS"
  protocol                  = "6" # TCP
  source                    = "0.0.0.0/0"
  source_type               = "CIDR_BLOCK"
  tcp_options {
    destination_port_range {
      min = 80
      max = 80
    }
  }
}

resource "oci_core_network_security_group" "app" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "nsg-app-${var.name_prefix}"
  freeform_tags  = var.tags
}
resource "oci_core_network_security_group_security_rule" "app_from_lb" {
  network_security_group_id = oci_core_network_security_group.app.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = oci_core_network_security_group.lb.id
  source_type               = "NETWORK_SECURITY_GROUP"
  tcp_options {
    destination_port_range {
      min = 3000
      max = 3000
    }
  }
}
resource "oci_core_network_security_group_security_rule" "app_from_containers" {
  network_security_group_id = oci_core_network_security_group.app.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = var.subnet_cidrs["containers"]
  source_type               = "CIDR_BLOCK"
  tcp_options {
    destination_port_range {
      min = 8001
      max = 8004
    }
  }
}

resource "oci_core_network_security_group" "containers" {
  compartment_id = var.compartment_ocid
  vcn_id         = oci_core_vcn.main.id
  display_name   = "nsg-containers-${var.name_prefix}"
  freeform_tags  = var.tags
}
resource "oci_core_network_security_group_security_rule" "containers_from_lb" {
  network_security_group_id = oci_core_network_security_group.containers.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = oci_core_network_security_group.lb.id
  source_type               = "NETWORK_SECURITY_GROUP"
  tcp_options {
    destination_port_range {
      min = 1
      max = 65535
    }
  }
}
resource "oci_core_network_security_group_security_rule" "containers_intra" {
  network_security_group_id = oci_core_network_security_group.containers.id
  direction                 = "INGRESS"
  protocol                  = "6"
  source                    = var.subnet_cidrs["containers"]
  source_type               = "CIDR_BLOCK"
  tcp_options {
    destination_port_range {
      min = 1
      max = 65535
    }
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "vcn_id" {
  value = oci_core_vcn.main.id
}

output "subnet_ids" {
  value = {
    lb         = oci_core_subnet.lb.id
    app        = oci_core_subnet.app.id
    containers = oci_core_subnet.containers.id
    func       = oci_core_subnet.func.id
    data       = oci_core_subnet.data.id
  }
}

output "nsg_ids" {
  value = {
    lb         = oci_core_network_security_group.lb.id
    app        = oci_core_network_security_group.app.id
    containers = oci_core_network_security_group.containers.id
  }
}
