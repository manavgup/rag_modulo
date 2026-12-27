"""Validate complete evidence from the root Poetry dependency scan.

Exit 0: valid evidence (validate), or valid evidence with no blocking findings
(gate). Exit 1: valid evidence with HIGH/CRITICAL findings. Exit 2: invalid or
missing input/report. Scanner failures are separately checked by the workflow.
"""

import argparse
import hashlib
import json
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path


def read_regular(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or non-regular file: {path.name}")
    return path.read_bytes()


def package_pair(name: str, version: str) -> tuple[str, str]:
    if not isinstance(name, str) or not name.strip() or not isinstance(version, str) or not version.strip():
        raise ValueError("Package name/version must be nonempty strings")
    return re.sub(r"[-_.]+", "-", name.lower()), version


def lock_pairs(path: Path) -> set[tuple[str, str]]:
    lock = tomllib.loads(read_regular(path).decode("utf-8"))
    packages = lock.get("package")
    if not isinstance(packages, list) or not packages or not lock.get("metadata", {}).get("lock-version"):
        raise ValueError("Poetry lock has no package inventory or lock metadata")
    return {package_pair(p["name"], p["version"]) for p in packages}


def prepare(root: Path, target: Path) -> None:
    manifest = read_regular(root / "pyproject.toml")
    tomllib.loads(manifest.decode("utf-8"))
    lock = read_regular(root / "poetry.lock")
    packages = lock_pairs(root / "poetry.lock")
    # Exclusive creation prevents stale or unrelated manifests from entering the scan.
    target.mkdir()
    (target / "pyproject.toml").write_bytes(manifest)
    (target / "poetry.lock").write_bytes(lock)
    print(f"Prepared canonical root Poetry input: {len(packages)} locked name/version pairs")
    print(f"poetry.lock SHA256: {hashlib.sha256(lock).hexdigest()}")


def check(lock: Path, report: Path) -> Counter[str]:
    expected = lock_pairs(lock)
    data = json.loads(read_regular(report))
    if data.get("SchemaVersion") != 2 or data.get("ArtifactType") != "filesystem":
        raise ValueError("Expected Trivy schema 2 filesystem JSON")
    results = data.get("Results")
    if not isinstance(results, list) or len(results) != 1:
        raise ValueError("Expected exactly one analyzed root Poetry lock result")
    result = results[0]
    if (result.get("Target"), result.get("Class"), result.get("Type")) != ("poetry.lock", "lang-pkgs", "poetry"):
        raise ValueError("Expected root poetry.lock (lang-pkgs, poetry)")
    packages = result.get("Packages")
    if not isinstance(packages, list) or not packages:
        raise ValueError("Empty analyzed package inventory")
    analyzed = {package_pair(p["Name"], p["Version"]) for p in packages}
    missing = expected - analyzed
    unexpected = analyzed - expected
    if missing or unexpected:
        raise ValueError(f"Package coverage mismatch: {len(missing)} missing, {len(unexpected)} unexpected")

    # Trivy omits Vulnerabilities when none exist. A present value must be a list.
    vulnerabilities = result.get("Vulnerabilities", [])
    if not isinstance(vulnerabilities, list):
        raise ValueError("Malformed vulnerability inventory")
    counts: Counter[str] = Counter()
    for finding in vulnerabilities:
        if (
            not isinstance(finding.get("VulnerabilityID"), str)
            or not finding["VulnerabilityID"].strip()
            or finding.get("Severity") not in {"HIGH", "CRITICAL"}
            or package_pair(finding["PkgName"], finding["InstalledVersion"]) not in analyzed
        ):
            raise ValueError("Malformed finding or finding outside the analyzed lock inventory")
        counts[finding["Severity"]] += 1
    print(f"Verified Poetry lock dependency evidence: {len(analyzed)}/{len(expected)} locked name/version pairs")
    print(
        f"HIGH={counts['HIGH']}, CRITICAL={counts['CRITICAL']} (finding instances; all locked groups, not image scan)"
    )
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("root", type=Path)
    prep.add_argument("target", type=Path)
    for command in ("validate", "gate"):
        check_parser = sub.add_parser(command)
        check_parser.add_argument("lock", type=Path)
        check_parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            prepare(args.root, args.target)
            return 0
        counts = check(args.lock, args.report)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"Invalid dependency scan evidence: {exc}", file=sys.stderr)
        return 2
    if args.command == "gate" and sum(counts.values()):
        print("Vulnerability gate blocked: HIGH/CRITICAL findings in the root Poetry lock", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
