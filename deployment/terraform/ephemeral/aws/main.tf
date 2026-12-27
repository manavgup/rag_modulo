locals {
  prefix = "rag-test-${var.run_id}"
  tags = {
    Project   = "rag-modulo"
    Purpose   = "ephemeral-test"
    RunId     = var.run_id
    ExpiresAt = var.expires_at
    ManagedBy = "terraform"
  }

  # No credentials or application configuration in user-data.
  expiry_service = <<-UNIT
    [Unit]
    Description=Terminate disposable RAG test VM at expiration

    [Service]
    Type=oneshot
    ExecStart=/usr/bin/systemctl poweroff
  UNIT

  expiry_timer = <<-UNIT
    [Unit]
    Description=Absolute expiration for disposable RAG test VM

    [Timer]
    OnCalendar=${replace(substr(var.expires_at, 0, 19), "T", " ")} UTC
    Persistent=true
    AccuracySec=1s
    Unit=rag-test-expiry.service

    [Install]
    WantedBy=timers.target
  UNIT
}

# Verify an explicit immutable AMI against official Canonical ownership.
data "aws_ami" "ubuntu" {
  most_recent = false
  owners      = ["099720109477"]
  filter {
    name   = "image-id"
    values = [var.ubuntu_ami_id]
  }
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

data "aws_caller_identity" "current" {}

# The run never reuses existing VPC, key or security group.
resource "aws_vpc" "test" {
  cidr_block           = "10.79.0.0/24"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = local.prefix }
}

resource "aws_subnet" "test" {
  vpc_id                  = aws_vpc.test.id
  cidr_block              = "10.79.0.0/26"
  map_public_ip_on_launch = false
  tags                    = { Name = local.prefix }
}

resource "aws_internet_gateway" "test" {
  vpc_id = aws_vpc.test.id
  tags   = { Name = local.prefix }
}

resource "aws_route_table" "test" {
  vpc_id = aws_vpc.test.id
  tags   = { Name = local.prefix }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.test.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.test.id
}

resource "aws_route_table_association" "test" {
  subnet_id      = aws_subnet.test.id
  route_table_id = aws_route_table.test.id
}

resource "aws_security_group" "test" {
  name        = local.prefix
  description = "One operator SSH address; no public application or database ports"
  vpc_id      = aws_vpc.test.id
  tags        = { Name = local.prefix }
}

resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.test.id
  description       = "Authorized operator SSH"
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
  cidr_ipv4         = var.ssh_source_cidr
}

# Egress for package/source/image downloads; AWS-provided VPC DNS/time services use link-local access.
resource "aws_vpc_security_group_egress_rule" "http" {
  security_group_id = aws_security_group.test.id
  description       = "Package download"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "https" {
  security_group_id = aws_security_group.test.id
  description       = "Public package and container registry download"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_key_pair" "test" {
  key_name   = local.prefix
  public_key = trimspace(var.admin_ssh_public_key)
}

resource "aws_instance" "test" {
  ami                                  = data.aws_ami.ubuntu.id
  instance_type                        = var.instance_type
  subnet_id                            = aws_subnet.test.id
  associate_public_ip_address          = true
  vpc_security_group_ids               = [aws_security_group.test.id]
  key_name                             = aws_key_pair.test.key_name
  monitoring                           = false
  ebs_optimized                        = true
  disable_api_termination              = false
  instance_initiated_shutdown_behavior = "terminate"
  user_data_replace_on_change          = true

  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
    instance_metadata_tags      = "disabled"
  }

  root_block_device {
    encrypted             = true
    delete_on_termination = true
    volume_type           = "gp3"
    volume_size           = var.disk_size_gb
    iops                  = 3000
    throughput            = 125
  }

  # Shared app bootstrap uses verified SSH, never Terraform state/user-data.
  user_data = "#cloud-config\n${yamlencode({
    ssh_pwauth   = false
    disable_root = true
    write_files = [
      {
        path        = "/etc/systemd/system/rag-test-expiry.service"
        permissions = "0644"
        content     = local.expiry_service
      },
      {
        path        = "/etc/systemd/system/rag-test-expiry.timer"
        permissions = "0644"
        content     = local.expiry_timer
      }
    ]
    runcmd = [
      ["systemctl", "daemon-reload"],
      ["systemctl", "enable", "--now", "rag-test-expiry.timer"],
      ["bash", "-c", "if [ \"$(date -u +%s)\" -ge \"$(date -u -d '${var.expires_at}' +%s)\" ]; then systemctl poweroff; fi"],
      ["systemctl", "is-active", "rag-test-expiry.timer"]
    ]
  })}"

  tags        = { Name = local.prefix }
  volume_tags = merge(local.tags, { Name = local.prefix })

  lifecycle {
    precondition {
      condition     = timecmp(var.expires_at, plantimestamp()) > 0 && timecmp(var.expires_at, timeadd(plantimestamp(), "3h")) <= 0
      error_message = "Expiration must be within the next three hours."
    }
    precondition {
      condition     = timecmp(var.expires_at, timestamp()) > 0
      error_message = "Refusing to apply an expired saved plan."
    }
  }

  depends_on = [
    aws_route.internet,
    aws_route_table_association.test,
    aws_vpc_security_group_ingress_rule.ssh,
    aws_vpc_security_group_egress_rule.http,
    aws_vpc_security_group_egress_rule.https,
    aws_iam_role.expiry
  ]
}
