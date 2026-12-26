"""Guard container CI event boundaries and image build inputs (issue #346)."""

import os
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _triggers(workflow: str) -> dict[str, Any]:
    # BaseLoader preserves the YAML 1.2 "on" key as a string.
    return yaml.load((WORKFLOWS / workflow).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["on"]


def _matches_paths(changed_paths: list[str], filters: list[str]) -> bool:
    """Evaluate the literal and ** patterns used here, including ordered exclusions.

    This covers the patterns used by these two workflows, not the entire Actions
    glob grammar. GitHub triggers a workflow if any changed path is included.
    """
    for path in changed_paths:
        included = False
        for pattern in filters:
            if fnmatchcase(path, pattern.removeprefix("!")):
                included = not pattern.startswith("!")
        if included:
            return True
    return False


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "docs/development/setup.md", "backend/README.md", "frontend/README.md"], False),
        (["pyproject.toml"], True),
        (["poetry.lock"], True),
        ([".dockerignore"], True),
        (["backend/rag_solution/services/pipeline_service.py"], True),
        (["backend/Dockerfile.backend"], True),
        (["backend/Dockerfile.backend.dockerignore"], True),
        (["frontend/src/App.tsx"], True),
        (["frontend/package-lock.json"], True),
        (["frontend/default.conf"], True),
        (["frontend/Dockerfile.frontend"], True),
        ([".github/workflows/publish.yml"], True),
        (["docker-compose-infra.yml"], False),
        (["docs/development/setup.md", "poetry.lock"], True),
    ],
)
def test_main_publish_path_filter(paths: list[str], expected: bool) -> None:
    triggers = _triggers("publish.yml")
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"]["branches"] == ["main"]
    assert _matches_paths(paths, triggers["push"]["paths"]) == expected


DEV_WORKFLOW = "dev-environment-ci.yml"


def _dev_jobs() -> dict[str, Any]:
    return yaml.load((WORKFLOWS / DEV_WORKFLOW).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["jobs"]


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _commit(repo: Path) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "test input")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def git_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test fixture")
    (repo / "README.md").write_text("baseline")
    return repo, _commit(repo)


def _classify(
    repo: Path, output: Path, base: str, head: str, event: str = "pull_request"
) -> subprocess.CompletedProcess[str]:
    commands = _dev_jobs()["classify-backend-build"]["steps"][-1]["run"]
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", commands],
        cwd=repo,
        env={
            **os.environ,
            "EVENT_NAME": event,
            "BASE_SHA": base,
            "HEAD_SHA": head,
            "GITHUB_OUTPUT": str(output),
            "RUNNER_TEMP": str(output.parent),
        },
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "docs/development/setup.md", "backend/README.md", "frontend/README.md"], False),
        (["backend/docs/example.py"], False),
        (["pyproject.toml"], True),
        (["poetry.lock"], True),
        ([".dockerignore"], True),
        (["backend/Dockerfile.backend"], True),
        (["backend/Dockerfile.backend.dockerignore"], True),
        (["backend/rag_solution/services/pipeline_service.py"], True),
        (["frontend/src/App.tsx", "frontend/package-lock.json"], False),
        ([".devcontainer/devcontainer.json"], True),
        (["docker-compose.dev.yml"], True),
        (["docker-compose.hotreload.yml"], True),
        (["docker-compose-infra.yml"], True),
        ([".github/workflows/dev-environment-ci.yml"], True),
        (["Makefile"], True),
        ([".env.example"], True),
        (["docs/development/setup.md", "poetry.lock"], True),
        (["frontend/odd\nbackend.py"], False),
    ],
)
def test_pr_dev_build_classifier(git_repo: tuple[Path, str], tmp_path: Path, paths: list[str], expected: bool) -> None:
    repo, base = git_repo
    for path in paths:
        target = repo / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text("changed")
    head = _commit(repo)
    output = tmp_path / "output"
    result = _classify(repo, output, base, head)
    assert result.returncode == 0, result.stderr
    assert output.read_text().strip() == f"required={str(expected).lower()}"


def test_classifier_uses_pr_merge_base_and_detects_renamed_build_input(
    git_repo: tuple[Path, str], tmp_path: Path
) -> None:
    repo, _ = git_repo
    (repo / "backend").mkdir()
    (repo / "backend" / "a.py").write_text("source")
    _commit(repo)
    _git(repo, "switch", "-c", "feature")
    _git(repo, "mv", "backend/a.py", "frontend.py")
    head = _commit(repo)
    _git(repo, "switch", "main")
    (repo / "README.md").write_text("base-only change")
    base = _commit(repo)
    output = tmp_path / "output"
    result = _classify(repo, output, base, head)
    assert result.returncode == 0, result.stderr
    assert output.read_text().strip() == "required=true"


def test_classifier_ignores_changes_only_on_base(git_repo: tuple[Path, str], tmp_path: Path) -> None:
    repo, _ = git_repo
    _git(repo, "switch", "-c", "feature")
    (repo / "README.md").write_text("documentation change")
    head = _commit(repo)
    _git(repo, "switch", "main")
    (repo / "backend").mkdir()
    (repo / "backend" / "base_only.py").write_text("already on main")
    base = _commit(repo)
    output = tmp_path / "output"
    result = _classify(repo, output, base, head)
    assert result.returncode == 0, result.stderr
    assert output.read_text().strip() == "required=false"


def test_classifier_rejects_missing_commit(git_repo: tuple[Path, str], tmp_path: Path) -> None:
    repo, head = git_repo
    output = tmp_path / "output"
    result = _classify(repo, output, "a" * 40, head)
    assert result.returncode != 0
    assert not output.exists()


def test_classifier_rejects_invalid_revision(git_repo: tuple[Path, str], tmp_path: Path) -> None:
    repo, head = git_repo
    output = tmp_path / "output"
    result = _classify(repo, output, "--output=anything", head)
    assert result.returncode != 0
    assert not output.exists()


def test_manual_dispatch_requires_build(git_repo: tuple[Path, str], tmp_path: Path) -> None:
    repo, _ = git_repo
    output = tmp_path / "output"
    result = _classify(repo, output, "", "", "workflow_dispatch")
    assert result.returncode == 0, result.stderr
    assert output.read_text().strip() == "required=true"


def test_stable_gate_has_no_event_paths_or_optional_heavy_job() -> None:
    triggers = _triggers(DEV_WORKFLOW)
    assert set(triggers) == {"pull_request", "workflow_dispatch"}
    assert triggers["pull_request"] == {"branches": ["main", "develop"]}
    jobs = _dev_jobs()
    heavy = jobs["test-dev-environment"]
    assert heavy["needs"] == "classify-backend-build"
    assert heavy["if"] == "needs.classify-backend-build.outputs.required == 'true'"
    assert heavy.get("continue-on-error") not in ("true", "True")
    assert all(step.get("continue-on-error") not in ("true", "True") for step in heavy["steps"])
    gate = jobs["backend-build-verification"]
    assert gate["name"] == "Backend build verification"
    assert set(gate["needs"]) == {"classify-backend-build", "test-dev-environment"}
    assert gate["if"] == "always()"
    assert gate["steps"][0]["env"] == {
        "CLASSIFIER_RESULT": "${{ needs.classify-backend-build.result }}",
        "BUILD_REQUIRED": "${{ needs.classify-backend-build.outputs.required }}",
        "BUILD_RESULT": "${{ needs.test-dev-environment.result }}",
    }


@pytest.mark.parametrize(
    ("classification", "required", "build", "expected"),
    [
        ("success", "true", "success", True),
        ("success", "false", "skipped", True),
        ("success", "true", "failure", False),
        ("success", "true", "cancelled", False),
        ("success", "true", "skipped", False),
        ("success", "true", "", False),
        ("success", "false", "failure", False),
        ("success", "false", "success", False),
        ("failure", "", "skipped", False),
        ("cancelled", "", "skipped", False),
        ("skipped", "false", "skipped", False),
        ("success", "", "skipped", False),
        ("", "false", "skipped", False),
    ],
)
def test_stable_gate_actual_script(classification: str, required: str, build: str, expected: bool) -> None:
    commands = _dev_jobs()["backend-build-verification"]["steps"][0]["run"]
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", commands],
        env={**os.environ, "CLASSIFIER_RESULT": classification, "BUILD_REQUIRED": required, "BUILD_RESULT": build},
        text=True,
        capture_output=True,
        check=False,
    )
    assert (result.returncode == 0) == expected, result.stderr
    if expected:
        assert "passed" in result.stdout or "not required" in result.stdout
