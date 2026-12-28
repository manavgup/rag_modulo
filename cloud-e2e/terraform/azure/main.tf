terraform {
  required_version = ">= 1.5.0"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 3.0"
    }
    tls = {
      source  = "hashicorp/tls"
      version = "~> 4.0"
    }
  }
  backend "azurerm" {}
}

provider "azurerm" {
  features {
    virtual_machine {
      delete_os_disk_on_deletion     = true
      graceful_shutdown              = false
      skip_shutdown_and_force_delete = true
    }
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
  subscription_id            = var.subscription_id
  skip_provider_registration = true
}

locals {
  prefix = "rag-e2e-${var.run_id}"
  tags = {
    Project   = "rag-modulo-e2e"
    RunId     = var.run_id
    TTL       = var.ttl_hours
    ManagedBy = "terraform"
  }
}

data "azurerm_resource_group" "e2e" {
  name = var.resource_group_name
}

# Generate SSH key pair for deployment
resource "tls_private_key" "e2e" {
  algorithm = "RSA"
  rsa_bits  = 4096
}

resource "azurerm_virtual_network" "e2e" {
  name                = "${local.prefix}-vnet"
  address_space       = ["10.81.0.0/24"]
  location            = var.location
  resource_group_name = data.azurerm_resource_group.e2e.name
  tags                = local.tags
}

resource "azurerm_subnet" "e2e" {
  name                 = "${local.prefix}-subnet"
  resource_group_name  = data.azurerm_resource_group.e2e.name
  virtual_network_name = azurerm_virtual_network.e2e.name
  address_prefixes     = ["10.81.0.0/26"]
}

resource "azurerm_network_security_group" "e2e" {
  name                = "${local.prefix}-nsg"
  location            = var.location
  resource_group_name = data.azurerm_resource_group.e2e.name
  tags                = local.tags
}

# Allow SSH for deployment
resource "azurerm_network_security_rule" "ssh" {
  name                        = "allow-ssh"
  priority                    = 100
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "22"
  source_address_prefix       = "*"
  destination_address_prefix  = "*"
  resource_group_name         = data.azurerm_resource_group.e2e.name
  network_security_group_name = azurerm_network_security_group.e2e.name
}

# Allow frontend HTTP
resource "azurerm_network_security_rule" "http" {
  name                        = "allow-frontend"
  priority                    = 110
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "3000"
  source_address_prefix       = "*"
  destination_address_prefix  = "*"
  resource_group_name         = data.azurerm_resource_group.e2e.name
  network_security_group_name = azurerm_network_security_group.e2e.name
}

# Allow backend API
resource "azurerm_network_security_rule" "api" {
  name                        = "allow-api"
  priority                    = 120
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_port_range           = "*"
  destination_port_range      = "8000"
  source_address_prefix       = "*"
  destination_address_prefix  = "*"
  resource_group_name         = data.azurerm_resource_group.e2e.name
  network_security_group_name = azurerm_network_security_group.e2e.name
}

resource "azurerm_subnet_network_security_group_association" "e2e" {
  subnet_id                 = azurerm_subnet.e2e.id
  network_security_group_id = azurerm_network_security_group.e2e.id
}

resource "azurerm_public_ip" "e2e" {
  name                = "${local.prefix}-pip"
  location            = var.location
  resource_group_name = data.azurerm_resource_group.e2e.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags
}

resource "azurerm_network_interface" "e2e" {
  name                = "${local.prefix}-nic"
  location            = var.location
  resource_group_name = data.azurerm_resource_group.e2e.name
  tags                = local.tags

  ip_configuration {
    name                          = "internal"
    subnet_id                     = azurerm_subnet.e2e.id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = azurerm_public_ip.e2e.id
  }

  depends_on = [azurerm_subnet_network_security_group_association.e2e]
}

resource "azurerm_linux_virtual_machine" "e2e" {
  name                            = "${local.prefix}-vm"
  resource_group_name             = data.azurerm_resource_group.e2e.name
  location                        = var.location
  size                            = var.vm_size
  admin_username                  = "azureuser"
  disable_password_authentication = true
  network_interface_ids           = [azurerm_network_interface.e2e.id]
  tags                            = local.tags

  admin_ssh_key {
    username   = "azureuser"
    public_key = tls_private_key.e2e.public_key_openssh
  }

  os_disk {
    name                 = "${local.prefix}-osdisk"
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = var.disk_size_gb
  }

  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }

  custom_data = base64encode(templatefile("${path.module}/cloud-init.yaml", {
    run_id     = var.run_id
    github_sha = var.github_sha
  }))

  boot_diagnostics {}
}
