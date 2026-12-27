#!/usr/bin/env python3
"""Read-only verification of the exact disposable Azure group after destroy."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from typing import Any


def _az(args: list[str]) -> Any:
    result = subprocess.run(
        ["az", *args, "--output", "json", "--only-show-errors"],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    if result.returncode:
        raise RuntimeError("Azure CLI failed; cannot verify cleanup")
    return json.loads(result.stdout)


def verify_cleanup(run_id: str, subscription_id: str) -> bool:
    """Return True only when the approved subscription proves group absence."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{4,22}[a-z0-9]", run_id):
        raise ValueError("Invalid test run ID")
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", subscription_id):
        raise ValueError("Invalid subscription ID")
    account = _az(["account", "show"])
    if not isinstance(account, dict) or str(account.get("id", "")).lower() != subscription_id.lower():
        raise RuntimeError("Wrong Azure subscription; refusing cleanup verification")
    exists = _az(["group", "exists", "--name", f"rag-ephemeral-{run_id}", "--subscription", subscription_id])
    if not isinstance(exists, bool):
        raise RuntimeError("Azure group existence check returned invalid data")
    return not exists


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--subscription-id", required=True)
    args = parser.parse_args()
    try:
        absent = verify_cleanup(args.run_id, args.subscription_id)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
        print("Cleanup verification failed; group absence is not proven.")
        return 2
    if not absent:
        print("Cleanup incomplete: the disposable resource group still exists.")
        return 1
    print("Verified: the exact disposable resource group is absent in the approved subscription.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
