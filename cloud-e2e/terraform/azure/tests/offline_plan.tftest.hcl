mock_provider "azurerm" {
  mock_data "azurerm_resource_group" {
    defaults = {
      name = "mock-rag-e2e"
    }
  }
}
mock_provider "tls" {}

run "isolated_vm_plan" {
  command = plan

  variables {
    subscription_id     = "00000000-0000-0000-0000-000000000001"
    resource_group_name = "mock-rag-e2e"
    run_id              = "offline-918"
    runner_cidr         = "192.0.2.4/32"
    github_sha          = "offline-test"
  }

  assert {
    condition     = azurerm_linux_virtual_machine.e2e.tags.RunId == "offline-918" && azurerm_linux_virtual_machine.e2e.disable_password_authentication
    error_message = "Run-scoped tags and SSH-only authentication must be retained."
  }

  assert {
    condition     = azurerm_network_security_rule.ssh.source_address_prefix == "192.0.2.4/32" && azurerm_network_security_rule.ssh.destination_port_range == "22"
    error_message = "Only the nominated runner may reach SSH."
  }
}
