terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
  }
  backend "s3" {}
}

provider "aws" {
  region = var.region
}

locals {
  prefix = "rag-e2e-${var.run_id}"
  common_tags = {
    Project   = "rag-modulo-e2e"
    RunId     = var.run_id
    TTL       = var.ttl_hours
    ManagedBy = "terraform"
  }
}

data "aws_caller_identity" "current" {}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"]
  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
  filter {
    name   = "root-device-type"
    values = ["ebs"]
  }
  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }
}

# Generate SSH key pair for deployment
resource "tls_private_key" "e2e" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "aws_key_pair" "e2e" {
  key_name   = local.prefix
  public_key = tls_private_key.e2e.public_key_openssh
  tags       = local.common_tags
}

resource "aws_vpc" "e2e" {
  cidr_block           = "10.80.0.0/24"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = merge(local.common_tags, { Name = local.prefix })
}

resource "aws_subnet" "e2e" {
  vpc_id                  = aws_vpc.e2e.id
  cidr_block              = "10.80.0.0/26"
  map_public_ip_on_launch = true
  tags                    = merge(local.common_tags, { Name = local.prefix })
}

resource "aws_internet_gateway" "e2e" {
  vpc_id = aws_vpc.e2e.id
  tags   = merge(local.common_tags, { Name = local.prefix })
}

resource "aws_route_table" "e2e" {
  vpc_id = aws_vpc.e2e.id
  tags   = merge(local.common_tags, { Name = local.prefix })
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.e2e.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.e2e.id
}

resource "aws_route_table_association" "e2e" {
  subnet_id      = aws_subnet.e2e.id
  route_table_id = aws_route_table.e2e.id
}

resource "aws_security_group" "e2e" {
  name        = local.prefix
  description = "RAG Modulo E2E test instance"
  vpc_id      = aws_vpc.e2e.id
  tags        = merge(local.common_tags, { Name = local.prefix })
}

# Allow SSH from anywhere (temporary for E2E testing)
resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.e2e.id
  description       = "SSH access for deployment"
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.common_tags
}

# Allow HTTP for frontend
resource "aws_vpc_security_group_ingress_rule" "http" {
  security_group_id = aws_security_group.e2e.id
  description       = "Frontend HTTP access"
  ip_protocol       = "tcp"
  from_port         = 3000
  to_port           = 3000
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.common_tags
}

# Allow backend API
resource "aws_vpc_security_group_ingress_rule" "api" {
  security_group_id = aws_security_group.e2e.id
  description       = "Backend API access"
  ip_protocol       = "tcp"
  from_port         = 8000
  to_port           = 8000
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.common_tags
}

resource "aws_vpc_security_group_egress_rule" "http" {
  security_group_id = aws_security_group.e2e.id
  description       = "HTTP outbound for package downloads"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.common_tags
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.e2e.id
  description       = "HTTPS outbound for package and container registry downloads"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
  tags              = local.common_tags
}

resource "aws_instance" "e2e" {
  ami                         = data.aws_ami.ubuntu.id
  instance_type               = var.instance_type
  subnet_id                   = aws_subnet.e2e.id
  associate_public_ip_address = true
  vpc_security_group_ids      = [aws_security_group.e2e.id]
  key_name                    = aws_key_pair.e2e.key_name
  monitoring                  = false
  ebs_optimized               = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    encrypted             = true
    delete_on_termination = true
    volume_type           = "gp3"
    volume_size           = var.disk_size_gb
    iops                  = 3000
    throughput            = 125
  }

  user_data = base64encode(templatefile("${path.module}/cloud-init.yaml", {
    run_id     = var.run_id
    github_sha = var.github_sha
  }))

  tags        = merge(local.common_tags, { Name = local.prefix })
  volume_tags = merge(local.common_tags, { Name = local.prefix })

  depends_on = [
    aws_route.internet,
    aws_route_table_association.e2e,
    aws_vpc_security_group_ingress_rule.ssh,
    aws_vpc_security_group_ingress_rule.http,
    aws_vpc_security_group_ingress_rule.api,
    aws_vpc_security_group_egress_rule.http,
    aws_vpc_security_group_egress_rule.https,
  ]
}
