terraform {
  required_version = ">= 1.7.0, < 2.0.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "= 4.65.0"
    }
  }
}

# Standalone root: deliberately does not inherit the repository's IBM backend.
# Credentials and subscription selection come from authorized CLI/OIDC environment.
provider "azurerm" {
  subscription_id                 = var.subscription_id
  resource_provider_registrations = "none"
  features {
    resource_group {
      prevent_deletion_if_contains_resources = true
    }
    virtual_machine {
      delete_os_disk_on_deletion = true
    }
  }
}

locals {
  name     = "rag-ephemeral-${var.run_id}"
  ssh_user = "ragrunner"
  tags = {
    project    = "rag-modulo"
    purpose    = "ephemeral-compose-smoke"
    run_id     = var.run_id
    expires_at = var.expires_at
  }
}

# Proof-only mode: use the dedicated owner-precreated empty group.
# Terraform never creates or deletes this resource group.
data "azurerm_resource_group" "runner" {
  name = local.name
  lifecycle {
    postcondition {
      condition     = var.run_id == "oidc647" && self.location == var.location && self.name == "rag-ephemeral-oidc647"
      error_message = "Refusing proof resources in any other group or location."
    }
  }
}

resource "azurerm_virtual_network" "runner" {
  name                = "${local.name}-vnet"
  location            = data.azurerm_resource_group.runner.location
  resource_group_name = data.azurerm_resource_group.runner.name
  address_space       = ["10.72.0.0/24"]
  tags                = local.tags
}

resource "azurerm_subnet" "runner" {
  name                 = "runner"
  resource_group_name  = data.azurerm_resource_group.runner.name
  virtual_network_name = azurerm_virtual_network.runner.name
  address_prefixes     = ["10.72.0.0/27"]
}

resource "azurerm_network_security_group" "runner" {
  name                = "${local.name}-nsg"
  location            = data.azurerm_resource_group.runner.location
  resource_group_name = data.azurerm_resource_group.runner.name
  tags                = local.tags
  security_rule {
    name                       = "ssh-from-operator-only"
    priority                   = 100
    direction                  = "Inbound"
    access                     = "Allow"
    protocol                   = "Tcp"
    source_port_range          = "*"
    destination_port_range     = "22"
    source_address_prefix      = var.ssh_source_cidr
    destination_address_prefix = "*"
  }
  # Override Azure's default VNet/load-balancer inbound rules too.
  security_rule {
    name                       = "deny-all-other-inbound"
    priority                   = 4096
    direction                  = "Inbound"
    access                     = "Deny"
    protocol                   = "*"
    source_port_range          = "*"
    destination_port_range     = "*"
    source_address_prefix      = "*"
    destination_address_prefix = "*"
  }
}

resource "azurerm_public_ip" "runner" {
  name                = "${local.name}-ip"
  location            = data.azurerm_resource_group.runner.location
  resource_group_name = data.azurerm_resource_group.runner.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags
}

resource "azurerm_network_interface" "runner" {
  name                = "${local.name}-nic"
  location            = data.azurerm_resource_group.runner.location
  resource_group_name = data.azurerm_resource_group.runner.name
  tags                = local.tags
  ip_configuration {
    name                          = "runner"
    subnet_id                     = azurerm_subnet.runner.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.runner.id
  }
}

resource "azurerm_network_interface_security_group_association" "runner" {
  network_interface_id      = azurerm_network_interface.runner.id
  network_security_group_id = azurerm_network_security_group.runner.id
}

resource "azurerm_linux_virtual_machine" "runner" {
  name                            = local.name
  location                        = data.azurerm_resource_group.runner.location
  resource_group_name             = data.azurerm_resource_group.runner.name
  size                            = var.vm_size
  admin_username                  = local.ssh_user
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.runner.id]
  secure_boot_enabled             = true
  vtpm_enabled                    = true
  tags                            = local.tags

  admin_ssh_key {
    username   = local.ssh_user
    public_key = trimspace(var.admin_ssh_public_key)
  }

  # Azure managed disks are encrypted at rest by default. No separate disk,
  # snapshot, image, registry, or managed database is created.
  os_disk {
    name                 = "${local.name}-os"
    caching              = "ReadWrite"
    storage_account_type = "StandardSSD_LRS"
    disk_size_gb         = var.disk_size_gb
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = var.ubuntu_image_version
  }

  # Prevent the VM from starting before the explicit deny/allow rules attach.
  depends_on = [azurerm_network_interface_security_group_association.runner]

  lifecycle {
    precondition {
      condition = try(
        timecmp(var.expires_at, timeadd(plantimestamp(), "30m")) >= 0 &&
        timecmp(var.expires_at, timeadd(plantimestamp(), "3h")) <= 0,
        false
      )
      error_message = "Expiry must be 30 minutes to 3 hours from the plan time. Generate a fresh plan immediately before an authorized apply."
    }
    precondition {
      condition     = try(timecmp(var.expires_at, timestamp()) > 0, false)
      error_message = "Refusing to apply an expired saved plan."
    }
  }
}

# Cost backstop only: auto-shutdown does NOT delete the disk, static public IP,
# resource group or any other billable resources. External teardown is mandatory.
resource "azurerm_dev_test_global_vm_shutdown_schedule" "runner" {
  virtual_machine_id    = azurerm_linux_virtual_machine.runner.id
  location              = data.azurerm_resource_group.runner.location
  enabled               = true
  daily_recurrence_time = try(formatdate("hhmm", var.expires_at), "0000")
  timezone              = "UTC"
  notification_settings {
    enabled = false
  }
  tags = local.tags
}

output "public_ip" {
  value = azurerm_public_ip.runner.ip_address
}
output "ssh_user" {
  value = local.ssh_user
}
output "expires_at" {
  value = var.expires_at
}
output "instance_id" {
  value = azurerm_linux_virtual_machine.runner.id
}
output "resource_group" {
  value = data.azurerm_resource_group.runner.name
}
