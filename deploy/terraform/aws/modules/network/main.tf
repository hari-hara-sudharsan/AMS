###############################################################################
# Network core — VPC + 5 subnets + 3 security groups + NAT Gateway.
# Mirrors ../../azure/modules/network's topology (public≈appgw, app≈app,
# containers≈aca, func≈func, data≈pe/reserved).
###############################################################################

resource "aws_vpc" "main" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = merge(var.tags, { Name = "vpc-${var.name_prefix}" })
}

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = merge(var.tags, { Name = "igw-${var.name_prefix}" })
}

# ── Subnets ─────────────────────────────────────────────────────────────────
# Public (ALB) subnets — one per AZ; an AWS ALB requires >= 2 AZs even though
# the rest of this stack (VM, containers) is single-AZ.
resource "aws_subnet" "public" {
  for_each                = var.public_subnet_cidrs
  vpc_id                  = aws_vpc.main.id
  cidr_block              = each.value
  availability_zone       = each.key
  map_public_ip_on_launch = true
  tags                    = merge(var.tags, { Name = "snet-public-${var.name_prefix}-${each.key}" })
}

resource "aws_subnet" "app" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = var.subnet_cidrs["app"]
  availability_zone = var.availability_zones[0]
  tags              = merge(var.tags, { Name = "snet-app-${var.name_prefix}" })
}

resource "aws_subnet" "containers" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = var.subnet_cidrs["containers"]
  availability_zone = var.availability_zones[0]
  tags              = merge(var.tags, { Name = "snet-containers-${var.name_prefix}" })
}

resource "aws_subnet" "func" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = var.subnet_cidrs["func"]
  availability_zone = var.availability_zones[0]
  tags              = merge(var.tags, { Name = "snet-func-${var.name_prefix}" })
}

resource "aws_subnet" "data" {
  vpc_id            = aws_vpc.main.id
  cidr_block        = var.subnet_cidrs["data"]
  availability_zone = var.availability_zones[0]
  tags              = merge(var.tags, { Name = "snet-data-${var.name_prefix}" })
}

# ── NAT Gateway (stable egress for private subnets) ─────────────────────────
resource "aws_eip" "nat" {
  domain = "vpc"
  tags   = merge(var.tags, { Name = "eip-nat-${var.name_prefix}" })
}

resource "aws_nat_gateway" "main" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.public[keys(var.public_subnet_cidrs)[0]].id
  tags          = merge(var.tags, { Name = "nat-${var.name_prefix}" })
  depends_on    = [aws_internet_gateway.main]
}

# ── Route tables ──────────────────────────────────────────────────────────
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
  tags = merge(var.tags, { Name = "rt-public-${var.name_prefix}" })
}

resource "aws_route_table_association" "public" {
  for_each       = aws_subnet.public
  subnet_id      = each.value.id
  route_table_id = aws_route_table.public.id
}

resource "aws_route_table" "private" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block     = "0.0.0.0/0"
    nat_gateway_id = aws_nat_gateway.main.id
  }
  tags = merge(var.tags, { Name = "rt-private-${var.name_prefix}" })
}

resource "aws_route_table_association" "app" {
  subnet_id      = aws_subnet.app.id
  route_table_id = aws_route_table.private.id
}

resource "aws_route_table_association" "containers" {
  subnet_id      = aws_subnet.containers.id
  route_table_id = aws_route_table.private.id
}

resource "aws_route_table_association" "func" {
  subnet_id      = aws_subnet.func.id
  route_table_id = aws_route_table.private.id
}

resource "aws_route_table_association" "data" {
  subnet_id      = aws_subnet.data.id
  route_table_id = aws_route_table.private.id
}

# ── Security groups ──────────────────────────────────────────────────────
resource "aws_security_group" "public" {
  name        = "sg-public-${var.name_prefix}"
  description = "ALB ingress from the internet on 80/443."
  vpc_id      = aws_vpc.main.id
  tags        = var.tags

  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "app" {
  name        = "sg-app-${var.name_prefix}"
  description = "Backend VM — reachable from the public ALB (3000) and from the containers subnet (8001-8004). No SSH from the internet."
  vpc_id      = aws_vpc.main.id
  tags        = var.tags

  ingress {
    from_port       = 3000
    to_port         = 3000
    protocol        = "tcp"
    security_groups = [aws_security_group.public.id]
  }
  ingress {
    from_port   = 8001
    to_port     = 8004
    protocol    = "tcp"
    cidr_blocks = [var.subnet_cidrs["containers"]]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "containers" {
  name        = "sg-containers-${var.name_prefix}"
  description = "ECS Fargate tasks — ingress from the public ALB(s) only."
  vpc_id      = aws_vpc.main.id
  tags        = var.tags

  ingress {
    from_port       = 0
    to_port         = 65535
    protocol        = "tcp"
    security_groups = [aws_security_group.public.id]
  }
  # Intra-subnet (gateway -> opa, task-to-task) traffic.
  ingress {
    from_port   = 0
    to_port     = 65535
    protocol    = "tcp"
    cidr_blocks = [var.subnet_cidrs["containers"]]
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# ── Outputs ─────────────────────────────────────────────────────────────────
output "vpc_id" {
  value = aws_vpc.main.id
}

output "subnet_ids" {
  value = {
    app        = aws_subnet.app.id
    containers = aws_subnet.containers.id
    func       = aws_subnet.func.id
    data       = aws_subnet.data.id
  }
}

output "public_subnet_ids" {
  description = "Public (ALB) subnet IDs, one per AZ — pass the values as a list to aws_lb.subnets."
  value       = [for s in aws_subnet.public : s.id]
}

output "security_group_ids" {
  value = {
    public     = aws_security_group.public.id
    app        = aws_security_group.app.id
    containers = aws_security_group.containers.id
  }
}
