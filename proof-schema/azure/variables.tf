variable "subscription_id" {
  type        = string
  description = "Explicitly approved personal Azure sandbox subscription ID (not credentials)."
  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.subscription_id))
    error_message = "Specify the UUID of the approved Azure subscription."
  }
}

variable "run_id" {
  type        = string
  description = "Unique short identifier for this isolated, disposable test run."
  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{4,22}[a-z0-9]$", var.run_id))
    error_message = "Use 6-24 lowercase letters/digits/hyphens, starting and ending with a letter or digit."
  }
}
variable "location" {
  type        = string
  description = "Approved Azure location for this prototype."
  default     = "canadacentral"
  validation {
    condition     = var.location == "canadacentral"
    error_message = "Only Canada Central is allowed for the first portability smoke run."
  }
}
variable "vm_size" {
  type        = string
  description = "Allowlisted x86-64 Azure VM size: default 8/32 or optional 16/64."
  default     = "Standard_D8as_v5"
  validation {
    condition     = contains(["Standard_D8as_v5", "Standard_D16as_v5"], var.vm_size)
    error_message = "Only Standard_D8as_v5 or Standard_D16as_v5 is allowlisted for this bounded test run."
  }
}
variable "disk_size_gb" {
  type        = number
  description = "Disposable OS disk, GiB. Azure rounds up to the applicable disk billing tier."
  default     = 150
  validation {
    condition = (
      var.disk_size_gb >= 100 && var.disk_size_gb <= 200 &&
      floor(var.disk_size_gb) == var.disk_size_gb
    )
    error_message = "Disk size must be a whole number from 100 to 200 GiB."
  }
}
variable "ubuntu_image_version" {
  type        = string
  description = "Exact version of Canonical:ubuntu-24_04-lts:server in Canada Central; never latest."
  validation {
    condition     = can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+$", var.ubuntu_image_version))
    error_message = "An exact numeric Azure Marketplace image version is required (not latest)."
  }
}
variable "admin_ssh_public_key" {
  type        = string
  description = "Operator's OPENSSH public key only; never supply the private key."
  validation {
    condition = can(regex(
      "^(ssh-rsa|ssh-ed25519) [A-Za-z0-9+/]+={0,2}( [^\\r\\n]*)?$",
      trimspace(var.admin_ssh_public_key)
    ))
    error_message = "Supply a single OpenSSH public key line, not a password/private key."
  }
}
variable "expires_at" {
  type        = string
  description = "UTC RFC3339 expiry, 30 minutes to 3 hours from a freshly generated plan."
  validation {
    condition = (
      can(regex("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", var.expires_at)) &&
      can(formatdate("YYYY-MM-DD hh:mm:ss", var.expires_at))
    )
    error_message = "Expiry must be a valid UTC RFC3339 timestamp ending in Z."
  }
}

variable "guest_identity_id" {
  type        = string
  description = "Only the owner-precreated data-plane-only guest identity."
  validation {
    condition     = var.guest_identity_id == "/subscriptions/${var.subscription_id}/resourceGroups/rag-guard-code647/providers/Microsoft.ManagedIdentity/userAssignedIdentities/rag-guest-code647"
    error_message = "Exact dedicated guest identity required."
  }
}

variable "bootstrap_cloud_init_b64" {
  type        = string
  sensitive   = true
  description = "Reviewed nonsecret cloud-init transport only, not application source."
  validation {
    condition     = can(base64decode(var.bootstrap_cloud_init_b64)) && length(var.bootstrap_cloud_init_b64) < 87384
    error_message = "Valid bounded cloud-init data required."
  }
}
