#!/usr/bin/env python3
"""Read-only verification of a single disposable AWS environment after destroy."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from typing import Any

REGION = "ca-central-1"


def _aws(args: list[str], not_found: str | None = None) -> dict[str, Any] | None:
    result = subprocess.run(
        ["aws", "--region", REGION, "--no-cli-pager", "--output", "json", *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode:
        if not_found is not None and re.search(r"\(" + re.escape(not_found) + r"\)", result.stderr):
            return None
        # Do not emit raw CLI errors; they may contain account/profile details.
        raise RuntimeError(f"{args[0]} {args[1]} failed; cannot verify cleanup")
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise RuntimeError(f"{args[0]} {args[1]} returned invalid data")
    return data


def verify_cleanup(run_id: str, account_id: str) -> list[str]:
    """Return only names/types of remaining resources in the specific run."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{2,40}", run_id):
        raise ValueError("Invalid test run ID")
    if not re.fullmatch(r"\d{12}", account_id):
        raise ValueError("Expected account ID must have 12 digits")
    identity = _aws(["sts", "get-caller-identity"])
    if identity is None or identity.get("Account") != account_id:
        raise RuntimeError("Wrong AWS account; refusing cleanup verification")

    prefix = f"rag-test-{run_id}"
    filters = [
        "--filters",
        f"Name=tag:RunId,Values={run_id}",
        "Name=tag:Project,Values=rag-modulo",
        "Name=tag:Purpose,Values=ephemeral-test",
    ]
    remaining: list[str] = []
    instance_data = _aws(["ec2", "describe-instances", *filters])
    if instance_data is None:
        raise RuntimeError("Instance inventory unavailable")
    for reservation in instance_data["Reservations"]:
        for instance in reservation["Instances"]:
            if instance["State"]["Name"] != "terminated":
                remaining.append(f"instance {instance['InstanceId']}")
    ec2_types = [
        ("describe-volumes", "Volumes", "VolumeId"),
        ("describe-vpcs", "Vpcs", "VpcId"),
        ("describe-subnets", "Subnets", "SubnetId"),
        ("describe-internet-gateways", "InternetGateways", "InternetGatewayId"),
        ("describe-route-tables", "RouteTables", "RouteTableId"),
        ("describe-security-groups", "SecurityGroups", "GroupId"),
        ("describe-key-pairs", "KeyPairs", "KeyName"),
    ]
    for operation, key, identifier in ec2_types:
        data = _aws(["ec2", operation, *filters])
        if data is None:
            raise RuntimeError(f"{operation} inventory unavailable")
        remaining.extend(f"{key} {resource[identifier]}" for resource in data[key])

    # IAM/Scheduler exact run names, not all-account enumeration.
    role = _aws(["iam", "get-role", "--role-name", f"{prefix}-expiry"], not_found="NoSuchEntity")
    if role is not None:
        remaining.append(f"expiry IAM role {prefix}-expiry")
    group = _aws(["scheduler", "get-schedule-group", "--name", prefix], not_found="ResourceNotFoundException")
    if group is not None:
        remaining.append(f"expiry schedule group {prefix}")
    # Stale tag results block a clean claim until subsequent verification.
    tags = _aws(
        [
            "resourcegroupstaggingapi", "get-resources", "--tag-filters",
            f"Key=RunId,Values={run_id}", "Key=Project,Values=rag-modulo",
            "Key=Purpose,Values=ephemeral-test",
        ]
    )
    if tags is None:
        raise RuntimeError("Tagged inventory unavailable")
    remaining.extend(f"tagged resource {item['ResourceARN']}" for item in tags["ResourceTagMappingList"])
    return remaining


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--account-id", required=True, help="Expected authorized AWS account ID")
    args = parser.parse_args()
    try:
        remaining = verify_cleanup(args.run_id, args.account_id)
    except (KeyError, TypeError, ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"Cleanup verification failed: {exc}")
        return 2
    if remaining:
        print("Cleanup incomplete:")
        for item in remaining:
            print(f"- {item}")
        return 1
    print("No remaining tagged test resources found; named scheduler group and IAM role absent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
