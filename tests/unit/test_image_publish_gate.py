"""Guard the exact-image promotion boundary (#346): no registry writes in these tests."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "scripts/image-publish-gate.py"
WORKFLOW = ROOT / ".github/workflows/publish.yml"
REPO = "ghcr.io/manavgup/rag_modulo"
FRONTEND_DIGEST = "sha256:" + "1" * 64
BACKEND_DIGEST = "sha256:" + "2" * 64
MAIN_SHA = "a" * 40


def test_builds_do_not_promote_unscanned_tags() -> None:
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) == {"push", "workflow_dispatch"}
    assert workflow["on"]["push"]["branches"] == ["main"]
    assert "scripts/image-publish-gate.py" in workflow["on"]["push"]["paths"]
    builds = [
        s
        for job in workflow["jobs"].values()
        for s in job["steps"]
        if s.get("uses", "").startswith("docker/build-push-action@")
    ]
    assert len(builds) == 2
    for build in builds:
        tags = build["with"]["tags"].splitlines()
        assert len(tags) == 1
        assert ":candidate-" in tags[0], "Build output must not immediately update production aliases"
        assert "${{ github.sha }}" in tags[0]
        assert "${{ github.run_id }}" in tags[0]
        assert "${{ github.run_attempt }}" in tags[0]


def test_publish_graph_requires_both_exact_digest_scans() -> None:
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    verify = workflow["jobs"]["build-and-verify"]
    promote = workflow["jobs"]["promote"]
    assert promote["needs"] == "build-and-verify"
    assert promote["concurrency"] == {"group": "rag-modulo-image-promotion", "cancel-in-progress": "false"}
    assert "always()" not in promote.get("if", "")
    assert "packages" in promote["permissions"]
    for service in ("frontend", "backend"):
        steps = [step for step in verify["steps"] if step.get("id") == f"scan-{service}"]
        assert len(steps) == 1
        scan = steps[0]
        assert scan["with"]["image-ref"] == f"{REPO}/{service}@${{{{ steps.build-{service}.outputs.digest }}}}"
        assert scan["with"]["format"] == "json"
        assert scan["with"]["list-all-pkgs"] == "true"
        assert scan["with"]["ignore-unfixed"] == "false"
        assert scan["with"]["scanners"] == "vuln"
        assert scan["env"]["TRIVY_IMAGE_SRC"] == "remote"
        assert scan.get("continue-on-error") != "true"
        assert "if" not in scan
    evidence = next(s for s in verify["steps"] if s.get("name") == "Validate both image scan reports")
    assert "python scripts/image-publish-gate.py verify frontend" in evidence["run"]
    assert "python scripts/image-publish-gate.py verify backend" in evidence["run"]
    assert evidence.get("continue-on-error") != "true"
    assert "if" not in evidence
    assert all("*" not in build["with"]["tags"] for build in verify["steps"] if "tags" in build.get("with", {}))
    artifact = next(s for s in verify["steps"] if s.get("name") == "Retain image scan evidence")
    assert artifact["with"]["if-no-files-found"] == "error"
    assert artifact["if"] == "always()"
    assert next(s for s in promote["steps"] if s.get("name") == "Promote verified image digests")["run"]
    assert "steps.build-frontend.outputs.digest" in verify["outputs"]["frontend-digest"]
    assert "steps.build-backend.outputs.digest" in verify["outputs"]["backend-digest"]


def report(service: str, digest: str) -> dict[str, Any]:
    ref = f"{REPO}/{service}@{digest}"
    result = {
        "SchemaVersion": 2,
        "ArtifactName": ref,
        "ArtifactType": "container_image",
        "Metadata": {"RepoDigests": [ref], "OS": {"Family": "debian", "Name": "12.15"}},
        "Results": [
            {
                "Class": "os-pkgs",
                "Type": "debian",
                "Target": "OS",
                "Packages": [{"Name": "libexample", "Version": "1.0"}],
            }
        ],
    }
    if service == "backend":
        result["Results"].append(
            {
                "Class": "lang-pkgs",
                "Type": "python-pkg",
                "Target": "Python",
                "Packages": [{"Name": "example", "Version": "1.0"}],
            }
        )
    return result


def verify(service: str, digest: str, path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GATE), "verify", service, f"{REPO}/{service}@{digest}", str(path)],
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize("service,digest", [("frontend", FRONTEND_DIGEST), ("backend", BACKEND_DIGEST)])
def test_clean_supported_image_with_package_inventory_passes(tmp_path: Path, service: str, digest: str) -> None:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report(service, digest)))
    result = verify(service, digest, path)
    assert result.returncode == 0, result.stderr
    assert "package inventory" in result.stdout
    assert "fixed HIGH/CRITICAL" in result.stdout


@pytest.mark.parametrize(
    "defect",
    ["invalid-json", "empty", "wrong-name", "wrong-digest", "wrong-type", "eosl", "no-os", "no-python", "no-packages"],
)
def test_missing_or_wrong_image_evidence_fails(tmp_path: Path, defect: str) -> None:
    data = report("backend", BACKEND_DIGEST)
    path = tmp_path / "report.json"
    if defect == "invalid-json":
        path.write_text("{not json")
    elif defect == "empty":
        path.write_text("{}")
    else:
        if defect == "wrong-name":
            data["ArtifactName"] = f"{REPO}/backend:latest"
        elif defect == "wrong-digest":
            data["Metadata"]["RepoDigests"] = [f"{REPO}/backend@{FRONTEND_DIGEST}"]
        elif defect == "wrong-type":
            data["ArtifactType"] = "filesystem"
        elif defect == "eosl":
            data["Metadata"]["OS"]["EOSL"] = True
        elif defect == "no-os":
            data["Results"].pop(0)
        elif defect == "no-python":
            data["Results"].pop()
        elif defect == "no-packages":
            data["Results"][0]["Packages"] = []
        path.write_text(json.dumps(data))
    result = verify("backend", BACKEND_DIGEST, path)
    assert result.returncode != 0
    assert "image evidence rejected:" in result.stderr


def test_missing_report_fails_closed(tmp_path: Path) -> None:
    result = verify("frontend", FRONTEND_DIGEST, tmp_path / "nonexistent.json")
    assert result.returncode != 0
    assert "image evidence rejected" in result.stderr


@pytest.mark.parametrize("defect", ["frontend-eosl", "backend-findings", "missing-backend", "both-valid"])
def test_actual_workflow_gate_shell_propagates_failures(tmp_path: Path, defect: str) -> None:
    workflow = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)
    command = next(
        step["run"]
        for step in workflow["jobs"]["build-and-verify"]["steps"]
        if step["name"] == "Validate both image scan reports"
    )
    (tmp_path / "scripts").mkdir()
    shutil.copyfile(GATE, tmp_path / "scripts/image-publish-gate.py")
    frontend = report("frontend", FRONTEND_DIGEST)
    backend = report("backend", BACKEND_DIGEST)
    if defect == "frontend-eosl":
        frontend["Metadata"]["OS"]["EOSL"] = True
    if defect == "backend-findings":
        backend["Results"][1]["Vulnerabilities"] = [finding("CRITICAL", "1.1")]
    (tmp_path / "frontend-image-scan.json").write_text(json.dumps(frontend))
    if defect != "missing-backend":
        (tmp_path / "backend-image-scan.json").write_text(json.dumps(backend))
    run = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", command],
        cwd=tmp_path,
        env={
            **os.environ,
            "FRONTEND_DIGEST": FRONTEND_DIGEST,
            "BACKEND_DIGEST": BACKEND_DIGEST,
            "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (run.returncode == 0) == (defect == "both-valid"), run.stdout + run.stderr
    if defect != "missing-backend":
        # Both reports get evaluated, even when the frontend fails.
        assert f"{REPO}/frontend@{FRONTEND_DIGEST}" in run.stdout
        assert f"{REPO}/backend@{BACKEND_DIGEST}" in run.stdout
    if defect == "frontend-eosl":
        assert "end-of-support" in run.stderr
    if defect == "backend-findings":
        assert "CVE-TEST-0000" in run.stderr
    if defect == "missing-backend":
        assert "backend-image-scan.json" in run.stderr


def finding(severity: str, fixed: str = "") -> dict[str, str]:
    return {
        "Severity": severity,
        "VulnerabilityID": "CVE-TEST-0000",
        "PkgName": "example",
        "InstalledVersion": "1.0",
        "FixedVersion": fixed,
    }


@pytest.mark.parametrize("severity", ["HIGH", "CRITICAL"])
def test_fixed_high_critical_findings_block_promotion(tmp_path: Path, severity: str) -> None:
    data = report("backend", BACKEND_DIGEST)
    data["Results"][1]["Vulnerabilities"] = [finding(severity, "1.1")]
    path = tmp_path / "report.json"
    path.write_text(json.dumps(data))
    result = verify("backend", BACKEND_DIGEST, path)
    assert result.returncode != 0
    assert "CVE-TEST-0000" in result.stderr


@pytest.mark.parametrize("severity", ["HIGH", "CRITICAL"])
def test_unfixed_high_critical_findings_block_promotion(tmp_path: Path, severity: str) -> None:
    data = report("backend", BACKEND_DIGEST)
    data["Results"][1]["Vulnerabilities"] = [finding(severity)]
    path = tmp_path / "report.json"
    path.write_text(json.dumps(data))
    result = verify("backend", BACKEND_DIGEST, path)
    assert result.returncode != 0
    assert "unfixed HIGH/CRITICAL=1" in result.stdout
    assert "CVE-TEST-0000" in result.stderr
    assert "no fixed version reported" in result.stderr


def test_lower_severity_is_reported_without_claiming_vulnerability_free_image(tmp_path: Path) -> None:
    data = report("backend", BACKEND_DIGEST)
    data["Results"][1]["Vulnerabilities"] = [finding("MEDIUM", "1.1")]
    path = tmp_path / "report.json"
    path.write_text(json.dumps(data))
    result = verify("backend", BACKEND_DIGEST, path)
    assert result.returncode == 0
    assert "total findings=1" in result.stdout
    assert "not a vulnerability-free image" in result.stdout


@pytest.fixture
def promotion_env(tmp_path: Path) -> dict[str, str]:
    """Fake gh and docker commands with a persistent registry map; no actual writes."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    gh = fake_bin / "gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        "assert sys.argv[1:]==['api','repos/manavgup/rag_modulo/git/ref/heads/main','--jq','.object.sha']\n"
        "if os.environ.get('GH_FAIL'): sys.exit(17)\n"
        "print(os.environ['MOCK_MAIN_SHA'])\n"
    )
    docker = fake_bin / "docker"
    docker.write_text(
        """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args=sys.argv[1:]
assert args[:2]==['buildx','imagetools']
log=Path(os.environ['MOCK_DOCKER_LOG'])
with log.open('a') as f:
    f.write(json.dumps(args)+'\\n')
state=Path(os.environ['MOCK_REGISTRY'])
tags=json.loads(state.read_text())
if args[2]=='inspect':
    ref=args[-1]
    assert args[3:5]==['--format','{{json .Manifest.Digest}}']
    if '@' in ref:
        digest=ref.split('@')[-1]
    else:
        digest=tags[ref]
    if os.environ.get('MOCK_WRONG_REF')==ref:
        digest='sha256:'+'f'*64
    print(json.dumps(digest))
elif args[2]=='create':
    assert args[3]=='--prefer-index=false'
    source=args[-1]
    assert '@sha256:' in source
    digest=source.split('@')[-1]
    for index, arg in enumerate(args):
        if arg=='--tag':
            tags[args[index+1]]=digest
    state.write_text(json.dumps(tags))
else:
    sys.exit(99)
"""
    )
    for executable in (gh, docker):
        executable.chmod(0o755)
    registry = tmp_path / "registry.json"
    registry.write_text("{}")
    return {
        **os.environ,
        "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        "GITHUB_REPOSITORY": "manavgup/rag_modulo",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_SHA": MAIN_SHA,
        "GITHUB_RUN_ID": "100",
        "GITHUB_RUN_NUMBER": "27",
        "GITHUB_RUN_ATTEMPT": "1",
        "MOCK_MAIN_SHA": MAIN_SHA,
        "MOCK_REGISTRY": str(registry),
        "MOCK_DOCKER_LOG": str(tmp_path / "docker.log"),
    }


def promote(env: dict[str, str], frontend_digest: str = FRONTEND_DIGEST) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(GATE), "promote", frontend_digest, BACKEND_DIGEST],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_out_of_order_old_run_cannot_overwrite_newer_main_tags(promotion_env: dict[str, str]) -> None:
    result = promote(promotion_env)
    assert result.returncode == 0, result.stderr
    registry = Path(promotion_env["MOCK_REGISTRY"])
    original = registry.read_text()
    tags = json.loads(original)
    for service, digest in (("frontend", FRONTEND_DIGEST), ("backend", BACKEND_DIGEST)):
        for tag in ("latest", "0.8.0", "1.0.27", f"sha-{MAIN_SHA}-run-100-attempt-1"):
            assert tags[f"{REPO}/{service}:{tag}"] == digest
    older_env = {**promotion_env, "GITHUB_SHA": "b" * 40, "GITHUB_RUN_ID": "99"}
    result = promote(older_env, "sha256:" + "f" * 64)
    assert result.returncode != 0
    assert "main moved" in result.stderr
    assert registry.read_text() == original
    calls = [json.loads(line) for line in Path(promotion_env["MOCK_DOCKER_LOG"]).read_text().splitlines()]
    assert sum(cmd[2] == "create" for cmd in calls) == 2


@pytest.mark.parametrize(
    "override",
    [
        {"GITHUB_REF": "refs/heads/feature"},
        {"GITHUB_REPOSITORY": "example/fork"},
        {"GH_FAIL": "1"},
        {"GITHUB_SHA": ""},
        {"GITHUB_RUN_ATTEMPT": ""},
        {"MOCK_WRONG_REF": f"{REPO}/backend@{BACKEND_DIGEST}"},
    ],
)
def test_invalid_promotion_context_makes_no_registry_writes(
    promotion_env: dict[str, str], override: dict[str, str]
) -> None:
    result = promote({**promotion_env, **override})
    assert result.returncode != 0
    assert json.loads(Path(promotion_env["MOCK_REGISTRY"]).read_text()) == {}


def test_mutable_or_missing_digest_cannot_be_promoted(promotion_env: dict[str, str]) -> None:
    for bad in ("", "latest", "sha256:incomplete"):
        assert promote(promotion_env, bad).returncode != 0
    assert not Path(promotion_env["MOCK_DOCKER_LOG"]).exists()


def test_mismatched_promoted_tag_is_not_reported_success(promotion_env: dict[str, str]) -> None:
    result = promote({**promotion_env, "MOCK_WRONG_REF": f"{REPO}/frontend:latest"})
    assert result.returncode != 0
    assert "digest mismatch" in result.stderr
