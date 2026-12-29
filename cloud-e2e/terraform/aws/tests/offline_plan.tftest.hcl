mock_provider "aws" {
  mock_data "aws_ami" {
    defaults = {
      id = "ami-0123456789abcdef0"
    }
  }
}
mock_provider "tls" {}

run "isolated_vm_plan" {
  command = plan

  variables {
    run_id      = "offline-918"
    runner_cidr = "192.0.2.4/32"
    github_sha  = "offline-test"
  }

  assert {
    condition     = aws_instance.e2e.tags.RunId == "offline-918" && aws_instance.e2e.root_block_device[0].encrypted && aws_instance.e2e.root_block_device[0].delete_on_termination
    error_message = "Run-scoped tags and encrypted disposable root disks must be retained."
  }

  assert {
    condition     = aws_vpc_security_group_ingress_rule.ssh.cidr_ipv4 == "192.0.2.4/32" && aws_vpc_security_group_ingress_rule.ssh.from_port == 22 && aws_vpc_security_group_ingress_rule.ssh.to_port == 22
    error_message = "Only the nominated runner may reach SSH."
  }
}
