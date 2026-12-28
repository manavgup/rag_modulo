output "vm_id" {
  description = "Azure VM resource ID"
  value       = azurerm_linux_virtual_machine.e2e.id
}

output "vm_name" {
  description = "Azure VM name"
  value       = azurerm_linux_virtual_machine.e2e.name
}

output "public_ip" {
  description = "Public IP address of the E2E VM"
  value       = azurerm_public_ip.e2e.ip_address
}

output "vnet_id" {
  description = "Virtual Network ID"
  value       = azurerm_virtual_network.e2e.id
}

output "subnet_id" {
  description = "Subnet ID"
  value       = azurerm_subnet.e2e.id
}

output "nsg_id" {
  description = "Network Security Group ID"
  value       = azurerm_network_security_group.e2e.id
}

output "run_id" {
  description = "Run identifier for this deployment"
  value       = var.run_id
}

output "ssh_private_key" {
  description = "SSH private key for connecting to the VM"
  value       = tls_private_key.e2e.private_key_pem
  sensitive   = true
}

output "ssh_user" {
  description = "SSH username"
  value       = "azureuser"
}
