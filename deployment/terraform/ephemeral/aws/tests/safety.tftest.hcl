mock_provider "aws" {
  override_during = plan
  mock_data "aws_ami" {
    defaults = { id = "ami-0123456789abcdef0" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_resource "aws_instance" {
    defaults = {
      id        = "i-0123456789abcdef0"
      arn       = "arn:aws:ec2:ca-central-1:123456789012:instance/i-0123456789abcdef0"
      public_ip = "203.0.113.42"
    }
  }
}

variables {
  account_id           = "123456789012"
  run_id               = "offline-example"
  admin_ssh_public_key = trimspace(file("tests/mock_ssh.pub"))
  ssh_source_cidr      = "203.0.113.5/32"
  ubuntu_ami_id        = "ami-0123456789abcdef0"
  expires_at           = timeadd(timestamp(), "2h")
}

run "isolated_ephemeral_plan" {
  command = plan
  assert {
    condition = (
      aws_instance.test.instance_type == "m6a.2xlarge" &&
      aws_instance.test.ami == var.ubuntu_ami_id
    )
    error_message = "Expected a pinned x86-64 VM."
  }
  assert {
    condition = (
      aws_instance.test.instance_initiated_shutdown_behavior == "terminate" &&
      aws_instance.test.root_block_device[0].encrypted &&
      aws_instance.test.root_block_device[0].delete_on_termination &&
      aws_instance.test.root_block_device[0].volume_size == 150 &&
      aws_instance.test.root_block_device[0].volume_type == "gp3"
    )
    error_message = "The disk must be encrypted and deleted when the VM terminates."
  }
  assert {
    condition = (
      aws_vpc_security_group_ingress_rule.ssh.cidr_ipv4 == var.ssh_source_cidr &&
      aws_vpc_security_group_ingress_rule.ssh.from_port == 22 &&
      aws_vpc_security_group_ingress_rule.ssh.to_port == 22 &&
      aws_vpc_security_group_ingress_rule.ssh.ip_protocol == "tcp" &&
      aws_instance.test.metadata_options[0].http_tokens == "required" &&
      aws_instance.test.metadata_options[0].http_put_response_hop_limit == 1
    )
    error_message = "Only one SSH IP may enter and IMDSv2 must be enforced."
  }
  assert {
    condition = (
      aws_scheduler_schedule.expiry.action_after_completion == "DELETE" &&
      aws_scheduler_schedule.expiry.schedule_expression_timezone == "UTC" &&
      aws_scheduler_schedule.expiry.schedule_expression == "at(${substr(var.expires_at, 0, 19)})" &&
      aws_scheduler_schedule.expiry.target[0].arn == "arn:aws:scheduler:::aws-sdk:ec2:terminateInstances" &&
      length(jsondecode(aws_scheduler_schedule.expiry.target[0].input).InstanceIds) == 1 &&
      jsondecode(aws_scheduler_schedule.expiry.target[0].input).InstanceIds[0] == aws_instance.test.id
    )
    error_message = "A single self-deleting cloud termination schedule must target exactly this VM."
  }
  assert {
    condition = (
      jsondecode(aws_iam_role_policy.expiry.policy).Statement[0].Action == "ec2:TerminateInstances" &&
      jsondecode(aws_iam_role_policy.expiry.policy).Statement[0].Resource == aws_instance.test.arn &&
      local.tags.ExpiresAt == var.expires_at &&
      local.tags.RunId == var.run_id
    )
    error_message = "Expiry role must be limited to this one instance ARN and resources tagged."
  }
  assert {
    condition = (
      output.ssh_user == "ubuntu" &&
      output.public_ip == "203.0.113.42" &&
      output.instance_id == "i-0123456789abcdef0" &&
      output.expires_at == var.expires_at
    )
    error_message = "Shared AWS/Azure contract must be stable."
  }
}

run "accept_fast_16vcpu_profile" {
  command = plan
  variables { instance_type = "m6a.4xlarge" }
  assert {
    condition = (
      aws_instance.test.instance_type == "m6a.4xlarge" &&
      aws_instance.test.root_block_device[0].volume_size == 150 &&
      aws_instance.test.root_block_device[0].delete_on_termination &&
      aws_vpc_security_group_ingress_rule.ssh.cidr_ipv4 == var.ssh_source_cidr &&
      aws_scheduler_schedule.expiry.action_after_completion == "DELETE" &&
      output.expires_at == var.expires_at
    )
    error_message = "The 16-vCPU/64-GiB option must retain disk, SSH and expiry protections."
  }
}

run "reject_public_ssh" {
  command = plan
  variables { ssh_source_cidr = "0.0.0.0/0" }
  expect_failures = [var.ssh_source_cidr]
}
run "reject_large_disk" {
  command = plan
  variables { disk_size_gb = 500 }
  expect_failures = [var.disk_size_gb]
}
run "reject_different_region" {
  command = plan
  variables { region = "us-east-1" }
  expect_failures = [var.region]
}
run "reject_wrong_arch_or_size" {
  command = plan
  variables { instance_type = "m7g.2xlarge" }
  expect_failures = [var.instance_type]
}
run "reject_private_key" {
  command = plan
  variables { admin_ssh_public_key = "not-an-openssh-public-key" }
  expect_failures = [var.admin_ssh_public_key]
}
run "reject_unpinned_image" {
  command = plan
  variables { ubuntu_ami_id = "latest" }
  expect_failures = [var.ubuntu_ami_id]
}
run "reject_long_lease" {
  command = plan
  variables { expires_at = timeadd(timestamp(), "4h") }
  expect_failures = [aws_instance.test]
}
run "reject_expired_lease" {
  command = plan
  variables { expires_at = timeadd(timestamp(), "-1h") }
  expect_failures = [aws_instance.test]
}

run "reject_invalid_account" {
  command = plan
  variables { account_id = "not-an-account" }
  expect_failures = [var.account_id]
}

run "reject_oversized_compute" {
  command = plan
  variables { instance_type = "m6a.8xlarge" }
  expect_failures = [var.instance_type]
}
