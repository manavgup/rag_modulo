variable "region" {
  description = "AWS region for E2E test resources"
  type        = string
  default     = "ca-central-1"
}

variable "run_id" {
  description = "Unique run identifier for resource isolation (GitHub run_id or similar)"
  type        = string
  validation {
    condition     = can(regex("^[a-z0-9-]+$", var.run_id)) && length(var.run_id) <= 32
    error_message = "run_id must be lowercase alphanumeric with hyphens, max 32 chars"
  }
}

variable "ttl_hours" {
  description = "Resource time-to-live in hours for tagging"
  type        = number
  default     = 3
}

variable "instance_type" {
  description = "EC2 instance type for the E2E test VM"
  type        = string
  default     = "m6a.2xlarge"
}

variable "disk_size_gb" {
  description = "Root disk size in GiB (needs 60+ for Docker images + volumes)"
  type        = number
  default     = 80
}

variable "github_sha" {
  description = "Git commit SHA being tested"
  type        = string
  default     = ""
}

variable "runner_cidr" {
  description = "CIDR of the GitHub Actions runner allowed to SSH into the VM"
  type        = string
  default     = "127.0.0.1/32"
}

variable "shutdown_minutes" {
  description = "Independent EC2 shutdown from boot, zero disables (legacy workflow)"
  type        = number
  default     = 0
  validation {
    condition     = var.shutdown_minutes == 0 || (var.shutdown_minutes >= 60 && var.shutdown_minutes <= 180 && floor(var.shutdown_minutes) == var.shutdown_minutes)
    error_message = "shutdown_minutes must be zero or an integer from 60 to 180"
  }
}
