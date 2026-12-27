"""Run actual Terraform input/lease conditions without external provider sockets.

Copies variable definitions and lifecycle guards from the real module, using
only Terraform's built-in terraform_data. Not provider-schema or API validation.
"""
import argparse
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TERRAFORM = os.environ.get("TERRAFORM", "terraform")


def run(provider: str) -> None:
    module = ROOT / provider
    test_file, first_negative, vm_address, size_var, fast_size = {
        "aws": (
            "safety.tftest.hcl", "reject_public_ssh", "aws_instance.test", "instance_type", "m6a.4xlarge"
        ),
        "azure": (
            "runner.tftest.hcl", "reject_open_ssh", "azurerm_linux_virtual_machine.runner",
            "vm_size", "Standard_D16as_v5"
        ),
    }[provider]
    lifecycle = re.search(r"^  lifecycle \{\n.*?^  \}", (module / "main.tf").read_text(), re.MULTILINE | re.DOTALL)
    assert lifecycle, "Missing actual instance lifecycle guard"
    tests = (module / "tests" / test_file).read_text()
    variables = re.search(r"^variables \{\n.*?^\}", tests, re.MULTILINE | re.DOTALL)
    assert variables, "Missing actual test variable fixtures"
    negative_tests = tests[tests.index(f'run "{first_negative}"') :].replace(vm_address, "terraform_data.lease")
    with tempfile.TemporaryDirectory(prefix=f"rag-{provider}-providerless-") as directory:
        root = Path(directory)
        shutil.copyfile(module / "variables.tf", root / "variables.tf")
        (root / "tests").mkdir()
        shutil.copyfile(module / "tests" / "mock_ssh.pub", root / "tests" / "mock_ssh.pub")
        (root / "main.tf").write_text(
            'terraform { required_version = ">= 1.11.4, < 2.0.0" }\n'
            'resource "terraform_data" "lease" {\n'
            "  input = var.expires_at\n"
            f"{lifecycle.group(0)}\n"
            "}\n"
        )
        (root / "safety.tftest.hcl").write_text(
            f"{variables.group(0)}\n"
            'run "accept_valid_lease" {\n  command = plan\n}\n'
            'run "accept_fast_16vcpu_profile" {\n  command = plan\n'
            f'  variables {{ {size_var} = "{fast_size}" }}\n}}\n'
            + negative_tests
        )
        subprocess.run([TERRAFORM, "init", "-backend=false", "-input=false", "-no-color"], cwd=root, check=True)
        subprocess.run([TERRAFORM, "validate", "-no-color"], cwd=root, check=True)
        expiry = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        subprocess.run([TERRAFORM, "test", "-no-color", f"-var=expires_at={expiry}"], cwd=root, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("aws", "azure"))
    run(parser.parse_args().provider)
