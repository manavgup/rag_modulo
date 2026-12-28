output "vm_id" {
  description = "Azure VM resource ID"
  value       = azurerm_linux_virtual_machine.e2e.id
}

output "public_ip" {
  description = "Public IP address of the E2E VM"
  value       = azurerm_public_ip.e2e.ip_address
}

output "vnet_id" {
  description = "Virtual network ID created for this run"
  value       = azurerm_virtual_network.e2e.id
}

output "subnet_id" {
  description = "Subnet ID created for this run"
  value       = azurerm_subnet.e2e.id
}

output "nsg_id" {
  description = "Network security group ID created for this run"
  value       = azurerm_network_security_group.e2e.id
}

output "nic_id" {
  description = "Network interface ID"
  value       = azurerm_network_interface.e2e.id
}

output "run_id" {
  description = "Run identifier for this deployment"
  value       = var.run_id
}
