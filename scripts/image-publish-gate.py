"""Validate actual Trivy image evidence and promote only exact verified digests."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = "ghcr.io/manavgup/rag_modulo"
GITHUB_REPO = "manavgup/rag_modulo"
SEVERITIES = {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"}
BLOCKING = {"HIGH", "CRITICAL"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def valid_digest(digest: str) -> bool:
    return re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is not None


def image_ref(service: str, digest: str) -> str:
    require(service in {"frontend", "backend"}, "unknown image service")
    require(valid_digest(digest), "expected an immutable sha256 image digest")
    return f"{REPO}/{service}@{digest}"


def object_value(value: Any, field: str) -> dict[str, Any]:
    require(isinstance(value, dict), f"invalid {field} object")
    return value


def list_value(value: Any, field: str) -> list[Any]:
    require(isinstance(value, list), f"invalid {field} list")
    return value


def nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def verify_image(service: str, ref: str, report_path: Path) -> None:
    """Require identity, OS and runtime package inventory, and explicit CVE policy."""
    require(ref == image_ref(service, ref.rsplit("@", 1)[-1]), "report reference is not our image digest")
    report = object_value(json.loads(report_path.read_text(encoding="utf-8")), "report")
    require(report.get("SchemaVersion") == 2, "unexpected report schema")
    require(report.get("ArtifactType") == "container_image", "not a container image scan")
    require(report.get("ArtifactName") == ref, "report artifact name does not match scanned digest")
    metadata = object_value(report.get("Metadata"), "Metadata")
    require(ref in list_value(metadata.get("RepoDigests"), "RepoDigests"), "report repo digest does not match")
    os_metadata = object_value(metadata.get("OS"), "OS metadata")
    require(nonempty_string(os_metadata.get("Family")) and nonempty_string(os_metadata.get("Name")), "missing OS")
    require(isinstance(os_metadata.get("EOSL", False), bool), "invalid OS support status")

    results = list_value(report.get("Results"), "Results")
    os_count = 0
    python_count = 0
    findings: list[dict[str, Any]] = []
    for result_raw in results:
        result = object_value(result_raw, "result")
        packages = list_value(result.get("Packages", []), "Packages")
        require(
            all(
                isinstance(pkg, dict) and nonempty_string(pkg.get("Name")) and nonempty_string(pkg.get("Version"))
                for pkg in packages
            ),
            "malformed package inventory",
        )
        if result.get("Class") == "os-pkgs" and result.get("Type") == os_metadata["Family"]:
            os_count += len(packages)
        if result.get("Class") == "lang-pkgs" and result.get("Type") == "python-pkg":
            python_count += len(packages)
        for vulnerability_raw in list_value(result.get("Vulnerabilities", []), "Vulnerabilities"):
            vulnerability = object_value(vulnerability_raw, "vulnerability")
            require(
                all(
                    nonempty_string(vulnerability.get(key))
                    for key in ("VulnerabilityID", "PkgName", "InstalledVersion")
                )
                and vulnerability.get("Severity") in SEVERITIES
                and isinstance(vulnerability.get("FixedVersion", ""), str),
                "malformed vulnerability evidence",
            )
            findings.append(vulnerability)

    require(os_count > 0, "missing OS package inventory")
    # The backend ships installed Python packages. The static nginx frontend
    # ships compiled assets, so lack of npm inventory in that *runtime* image
    # is not evidence of a missing scan; source dependencies are scanned separately.
    require(service != "backend" or python_count > 0, "missing backend Python package inventory")
    print(f"{ref}: package inventory OS={os_count} Python={python_count}; total findings={len(findings)}")
    require(
        not os_metadata.get("EOSL", False),
        f"OS {os_metadata['Family']} {os_metadata['Name']} is end-of-support; scan coverage can be incomplete",
    )
    high = [v for v in findings if v["Severity"] in BLOCKING]
    fixed = [v for v in high if v.get("FixedVersion", "").strip()]
    unfixed = [v for v in high if not v.get("FixedVersion", "").strip()]
    print(f"fixed HIGH/CRITICAL={len(fixed)}; unfixed HIGH/CRITICAL={len(unfixed)}")
    for vulnerability in unfixed:
        print(
            f"BLOCKING {vulnerability['Severity']} {vulnerability['VulnerabilityID']} "
            f"{vulnerability['PkgName']} {vulnerability['InstalledVersion']} (no fixed version reported)",
            file=sys.stderr,
        )
    for vulnerability in fixed:
        print(
            f"BLOCKING {vulnerability['Severity']} {vulnerability['VulnerabilityID']} "
            f"{vulnerability['PkgName']} {vulnerability['InstalledVersion']} -> {vulnerability['FixedVersion']}",
            file=sys.stderr,
        )
    # No automatic waiver for unfixed findings. Any future exception policy
    # requires an explicit, independently reviewed, time-bound decision.
    require(not high, "all HIGH/CRITICAL findings (fixed and unfixed) block image promotion")
    print("Met HIGH/CRITICAL promotion policy; not a vulnerability-free image.")


def command(*args: str) -> str:
    """Run a trusted CLI without shell interpolation; failures abort promotion."""
    return subprocess.check_output(args, text=True).strip()


def assert_registry_digest(ref: str, expected: str) -> None:
    digest = json.loads(
        command("docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest.Digest}}", ref)
    )
    require(digest == expected, f"registry digest mismatch for {ref}: expected {expected}, got {digest}")


def confirm_main_head(commit: str) -> None:
    current = command("gh", "api", f"repos/{GITHUB_REPO}/git/ref/heads/main", "--jq", ".object.sha")
    require(current == commit, f"main moved: candidate {commit}, current main {current}; rerun from current main")


def promote_images(frontend_digest: str, backend_digest: str) -> None:
    """Run only inside the serialized promotion job after both scan gates pass."""
    require(os.environ.get("GITHUB_REPOSITORY") == GITHUB_REPO, "unexpected publishing repository")
    require(os.environ.get("GITHUB_REF") == "refs/heads/main", "publication is only allowed from main")
    commit = os.environ.get("GITHUB_SHA", "")
    require(re.fullmatch(r"[0-9a-f]{40}", commit) is not None, "invalid source commit")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_number = os.environ.get("GITHUB_RUN_NUMBER", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    for value in (run_id, run_number, attempt):
        require(re.fullmatch(r"[1-9][0-9]*", value) is not None, "invalid GitHub run identity")
    sources = [
        (image_ref("frontend", frontend_digest), frontend_digest),
        (image_ref("backend", backend_digest), backend_digest),
    ]
    # Check both remote sources before touching any published alias.
    for source, digest in sources:
        assert_registry_digest(source, digest)
    # GitHub concurrency alone has no FIFO guarantee. Check the actual main head
    # *inside* the single promotion lock, after source verification.
    # A docs-only merge may also supersede a candidate; fail closed and rerun
    # on current main rather than silently leave an apparently-current release.
    confirm_main_head(commit)
    for source, digest in sources:
        repo = source.split("@", 1)[0]
        tags = [
            f"{repo}:sha-{commit}-run-{run_id}-attempt-{attempt}",
            f"{repo}:1.0.{run_number}",
            f"{repo}:0.8.0",
            f"{repo}:latest",
        ]
        args = ["docker", "buildx", "imagetools", "create", "--prefer-index=false"]
        for tag in tags:
            args.extend(["--tag", tag])
        command(*args, source)
        for tag in tags:
            assert_registry_digest(tag, digest)
            print(f"Promoted {tag} -> {digest}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    verify = sub.add_parser("verify", help="validate a Trivy JSON image report")
    verify.add_argument("service", choices=("frontend", "backend"))
    verify.add_argument("reference")
    verify.add_argument("report", type=Path)
    promote = sub.add_parser("promote", help="promote two verified image digests (serialized job only)")
    promote.add_argument("frontend_digest")
    promote.add_argument("backend_digest")
    args = parser.parse_args()
    try:
        if args.action == "verify":
            verify_image(args.service, args.reference, args.report)
        else:
            promote_images(args.frontend_digest, args.backend_digest)
    except (ValueError, OSError, TypeError, subprocess.CalledProcessError) as exc:
        label = "image evidence rejected" if args.action == "verify" else "image promotion failed"
        print(f"{label}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
