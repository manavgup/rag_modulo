# All tests use mock plans. No Azure credentials, operations, or live resources.
mock_provider "azurerm" {}

variables {
  subscription_id      = "00000000-0000-4000-8000-000000000000"
  run_id               = "fixture-001"
  admin_ssh_public_key = trimspace(file("tests/mock_ssh.pub"))
  ssh_source_cidr      = "203.0.113.40/32"
  ubuntu_image_version = "24.04.202501010"
}

run "bounded_secure_plan" {
  command = plan
  assert {
    condition = (
      azurerm_resource_group.runner.name == "rag-ephemeral-fixture-001" &&
      azurerm_resource_group.runner.location == "canadacentral" &&
      azurerm_resource_group.runner.tags["expires_at"] == var.expires_at &&
      azurerm_resource_group.runner.tags["run_id"] == var.run_id
    )
    error_message = "Run must have its own named, expiring Canada Central resource group."
  }
  assert {
    condition = (
      length(azurerm_network_security_group.runner.security_rule) == 2 &&
      length([
        for rule in azurerm_network_security_group.runner.security_rule : rule
        if(
          rule.access == "Allow" &&
          rule.direction == "Inbound" &&
          rule.protocol == "Tcp" &&
          rule.destination_port_range == "22" &&
          rule.source_address_prefix == var.ssh_source_cidr
        )
      ]) == 1 &&
      length([
        for rule in azurerm_network_security_group.runner.security_rule : rule
        if(
          rule.access == "Deny" &&
          rule.direction == "Inbound" &&
          rule.destination_port_range == "*" &&
          rule.source_address_prefix == "*"
        )
      ]) == 1
    )
    error_message = "Only authorized SSH may enter; every other inbound port must be explicitly denied."
  }
  assert {
    condition = (
      azurerm_linux_virtual_machine.runner.size == "Standard_D8as_v5" &&
      azurerm_linux_virtual_machine.runner.disable_password_authentication &&
      azurerm_linux_virtual_machine.runner.secure_boot_enabled &&
      azurerm_linux_virtual_machine.runner.vtpm_enabled &&
      azurerm_linux_virtual_machine.runner.admin_username == "ragrunner" &&
      azurerm_linux_virtual_machine.runner.admin_password == null &&
      azurerm_linux_virtual_machine.runner.os_disk[0].disk_size_gb == 150 &&
      azurerm_linux_virtual_machine.runner.os_disk[0].storage_account_type == "StandardSSD_LRS"
    )
    error_message = "VM must retain cost cap, SSH-only authentication, secure boot and disposable disk."
  }
  assert {
    condition = (
      azurerm_linux_virtual_machine.runner.source_image_reference[0].publisher == "Canonical" &&
      azurerm_linux_virtual_machine.runner.source_image_reference[0].offer == "ubuntu-24_04-lts" &&
      azurerm_linux_virtual_machine.runner.source_image_reference[0].sku == "server" &&
      azurerm_linux_virtual_machine.runner.source_image_reference[0].version == var.ubuntu_image_version &&
      azurerm_public_ip.runner.sku == "Standard"
    )
    error_message = "Plan must pin exact Canonical Ubuntu x64 image version and use Standard public IP."
  }
  assert {
    condition = (
      azurerm_dev_test_global_vm_shutdown_schedule.runner.enabled &&
      azurerm_dev_test_global_vm_shutdown_schedule.runner.daily_recurrence_time == formatdate("hhmm", var.expires_at) &&
      azurerm_dev_test_global_vm_shutdown_schedule.runner.timezone == "UTC" &&
      output.expires_at == var.expires_at &&
      output.ssh_user == "ragrunner"
    )
    error_message = "Expiration and shutdown schedule must remain consistent with the shared contract."
  }
}

run "accept_fast_16vcpu_profile" {
  command = plan
  variables {
    vm_size = "Standard_D16as_v5"
  }
  assert {
    condition = (
      azurerm_linux_virtual_machine.runner.size == "Standard_D16as_v5" &&
      azurerm_linux_virtual_machine.runner.os_disk[0].disk_size_gb == 150 &&
      azurerm_linux_virtual_machine.runner.disable_password_authentication &&
      azurerm_dev_test_global_vm_shutdown_schedule.runner.enabled &&
      output.expires_at == var.expires_at &&
      length(azurerm_network_security_group.runner.security_rule) == 2
    )
    error_message = "The 16-vCPU/64-GiB option must retain disk, SSH and expiry protections."
  }
}

run "reject_open_ssh" {
  command = plan
  variables {
    ssh_source_cidr = "0.0.0.0/0"
  }
  expect_failures = [var.ssh_source_cidr]
}
run "reject_invalid_ipv4" {
  command = plan
  variables {
    ssh_source_cidr = "999.1.1.1/32"
  }
  expect_failures = [var.ssh_source_cidr]
}
run "reject_oversized_disk" {
  command = plan
  variables {
    disk_size_gb = 1000
  }
  expect_failures = [var.disk_size_gb]
}
run "reject_expensive_size" {
  command = plan
  variables {
    vm_size = "Standard_D128s_v5"
  }
  expect_failures = [var.vm_size]
}
run "reject_unapproved_location" {
  command = plan
  variables {
    location = "eastus"
  }
  expect_failures = [var.location]
}
run "reject_latest_image" {
  command = plan
  variables {
    ubuntu_image_version = "latest"
  }
  expect_failures = [var.ubuntu_image_version]
}
run "reject_private_key_input" {
  command = plan
  variables {
    admin_ssh_public_key = "not an ssh public key"
  }
  expect_failures = [var.admin_ssh_public_key]
}
run "reject_invalid_expiry" {
  command = plan
  variables {
    expires_at = "never"
  }
  expect_failures = [var.expires_at]
}
run "reject_stale_expiry" {
  command = plan
  variables {
    expires_at = "2020-01-01T00:00:00Z"
  }
  expect_failures = [azurerm_linux_virtual_machine.runner]
}
run "reject_unbounded_expiry" {
  command = plan
  variables {
    expires_at = "9999-01-01T00:00:00Z"
  }
  expect_failures = [azurerm_linux_virtual_machine.runner]
}

run "reject_invalid_subscription" {
  command = plan
  variables {
    subscription_id = "not-a-subscription"
  }
  expect_failures = [var.subscription_id]
}

run "reject_too_short_expiry" {
  command = plan
  variables {
    expires_at = timeadd(timestamp(), "10m")
  }
  expect_failures = [azurerm_linux_virtual_machine.runner]
}

run "reject_oversized_compute" {
  command = plan
  variables {
    vm_size = "Standard_D32as_v5"
  }
  expect_failures = [var.vm_size]
}
