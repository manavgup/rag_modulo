variable "account_id" {
  description = "Explicitly approved personal AWS sandbox account ID (not credentials)."
  type        = string
  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Specify the 12-digit approved AWS account ID."
  }
}

variable "region" {
  description = "AWS Canada Central only for this test environment."
  type        = string
  default     = "ca-central-1"
  validation {
    condition     = var.region == "ca-central-1"
    error_message = "This test module is limited to ca-central-1."
  }
}

variable "run_id" {
  description = "Unique lowercase identifier for one isolated disposable test; never reuse."
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{2,40}$", var.run_id))
    error_message = "run_id must be 3–41 lowercase alphanumeric/hyphen characters."
  }
}

variable "admin_ssh_public_key" {
  description = "Operator OpenSSH public key; never supply a private key."
  type        = string
  validation {
    condition     = can(regex("^(ssh-ed25519|ssh-rsa) [A-Za-z0-9+/=]+( [^\\r\\n]+)?$", trimspace(var.admin_ssh_public_key)))
    error_message = "Provide a single OpenSSH ed25519 or RSA public key."
  }
}

variable "ssh_source_cidr" {
  description = "One authorized public operator IPv4 address in /32 CIDR notation."
  type        = string
  validation {
    condition = (
      can(cidrhost(var.ssh_source_cidr, 0)) &&
      can(regex("^[0-9.]+/32$", var.ssh_source_cidr)) &&
      var.ssh_source_cidr != "0.0.0.0/32"
    )
    error_message = "SSH source must be one IPv4 /32, not a public-open range."
  }
}

variable "expires_at" {
  description = "Absolute UTC expiration YYYY-MM-DDTHH:MM:SSZ; future and no more than 3 hours from plan."
  type        = string
  validation {
    condition = (
      can(timecmp(var.expires_at, var.expires_at)) &&
      can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", var.expires_at))
    )
    error_message = "Use an absolute UTC RFC3339 timestamp."
  }
}

variable "ubuntu_ami_id" {
  description = "Pinned Canonical Ubuntu Server 24.04 amd64 gp3 AMI ID in ca-central-1."
  type        = string
  validation {
    condition     = can(regex("^ami-[0-9a-f]{17}$", var.ubuntu_ami_id))
    error_message = "Pin the verified regional AMI ID."
  }
}

variable "disk_size_gb" {
  description = "Encrypted gp3 root disk in GiB; removed on termination."
  type        = number
  default     = 150
  validation {
    condition     = var.disk_size_gb >= 100 && var.disk_size_gb <= 200 && floor(var.disk_size_gb) == var.disk_size_gb
    error_message = "Select an integer disk size from 100 to 200 GiB."
  }
}

variable "instance_type" {
  description = "Allowlisted x86-64 on-demand test instance: default 8/32 or optional 16/64; no GPU or Spot."
  type        = string
  default     = "m6a.2xlarge"
  validation {
    condition     = contains(["m6a.2xlarge", "m6i.2xlarge", "m7i.2xlarge", "m6a.4xlarge"], var.instance_type)
    error_message = "Choose an allowlisted 8-vCPU/32-GiB instance or m6a.4xlarge (16 vCPU/64 GiB)."
  }
}
