variable "subscription_id" {
  description = "Azure subscription ID"
  type        = string
}

variable "resource_group_name" {
  description = "Azure resource group name (pre-created)"
  type        = string
  default     = "rag-modulo-e2e-rg"
}

variable "location" {
  description = "Azure region for E2E test resources"
  type        = string
  default     = "canadacentral"
}

variable "run_id" {
  description = "Unique run identifier for resource isolation"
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

variable "vm_size" {
  description = "Azure VM size for the E2E test VM"
  type        = string
  default     = "Standard_B4ms"
}

variable "disk_size_gb" {
  description = "OS disk size in GiB (needs 60+ for Docker images + volumes)"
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
