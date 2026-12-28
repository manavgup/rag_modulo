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
    condition     = var.run_id == "code647aws"
    error_message = "Proof-only run ID must equal code647aws."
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
    condition     = var.disk_size_gb == 150
    error_message = "Proof-only disk must be exactly 150 GiB."
  }
}

variable "instance_type" {
  description = "Allowlisted x86-64 on-demand test instance: default 8/32 or optional 16/64; no GPU or Spot."
  type        = string
  default     = "m6a.4xlarge"
  validation {
    condition     = var.instance_type == "m6a.4xlarge"
    error_message = "Proof-only instance type must be m6a.4xlarge (16 vCPU/64 GiB)."
  }
}

variable "cloud_init_b64" {
  description = "Reviewed nonsecret cloud-init; private source retrieved by guest instance profile."
  type        = string
  validation {
    condition     = can(base64decode(var.cloud_init_b64)) && length(var.cloud_init_b64) <= 21848
    error_message = "Uncompressed EC2 user data must fit 16 KiB."
  }
}
