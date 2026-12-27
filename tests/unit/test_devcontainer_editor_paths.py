"""Regression checks for the Codespaces editor's local project paths."""

import importlib.machinery
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def _editor_settings():
    config = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
    return config["customizations"]["vscode"]["settings"]


def test_editor_analysis_roots_resolve_repository_packages():
    """Resolve package roots from the actual editor configuration, not cwd or ambient PYTHONPATH."""
    paths = _editor_settings()["python.analysis.extraPaths"]
    assert paths
    assert all(not Path(path).is_absolute() for path in paths)
    resolved = [str((ROOT / path).resolve()) for path in paths]
    assert all(Path(path).is_dir() for path in resolved)

    for package in ("core", "rag_solution", "vectordbs"):
        spec = importlib.machinery.PathFinder.find_spec(package, resolved)
        assert spec is not None, package
        assert spec.origin == str(ROOT / "backend" / package / "__init__.py")


def test_makefile_editor_launch_uses_real_workspace_status_target(tmp_path):
    """Run the actual configured command in an isolated checkout with a read-only Docker stand-in."""
    settings = _editor_settings()
    assert settings["makefile.buildBeforeLaunch"] is False
    launch = settings["makefile.launchConfigurations"][0]
    workspace = tmp_path / "different-checkout"
    workspace.mkdir()
    shutil.copy2(ROOT / "Makefile", workspace / "Makefile")
    (workspace / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts/infra-compose.sh", workspace / "scripts/infra-compose.sh")
    assert launch["cwd"] == "${workspaceFolder}"
    assert Path(launch["binaryPath"]).is_absolute()
    assert launch["binaryArgs"] == ["local-dev-status"]

    docker_stub = tmp_path / "docker"
    docker_stub.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        '  "compose version --short") echo 2.40.3;;\n'
        '  "compose version"|"buildx version"|"compose -p rag-modulo-codespaces -f docker-compose-infra.yml -f docker-compose-infra.codespaces.yml ps") exit 0;;\n'
        '  *) echo "Unexpected Docker invocation: $*" >&2; exit 1;;\n'
        "esac\n"
    )
    docker_stub.chmod(0o700)
    result = subprocess.run(
        [launch["binaryPath"], *launch["binaryArgs"]],
        cwd=workspace,
        env={**os.environ, "CODESPACES": "true", "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Local Development Status" in result.stdout
    assert "Infrastructure:" in result.stdout
    assert not (workspace / ".dev-pids").exists()
