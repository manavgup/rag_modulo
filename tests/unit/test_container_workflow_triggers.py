"""Guard container CI event boundaries and image build inputs (issue #346)."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _triggers(workflow: str) -> dict[str, Any]:
    # BaseLoader preserves the YAML 1.2 "on" key as a string.
    return yaml.load((WORKFLOWS / workflow).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["on"]


def _publish_pattern_matches(path: str, pattern: str) -> bool:
    """Match only the published workflow's current literals and glob forms.

    Refuse unfamiliar forms rather than silently modeling them with fnmatch,
    whose treatment of path separators differs from GitHub Actions.
    """
    if pattern in ("backend/**", "frontend/**"):
        return path.startswith(pattern.removesuffix("**"))
    if pattern == "**/*.md":
        return path.endswith(".md")
    if pattern == "**/docs/**":
        return "docs" in path.split("/")[:-1]
    assert not any(c in pattern for c in "*?[]+!"), f"Unsupported publish pattern: {pattern}"
    return path == pattern


def _matches_paths(changed_paths: list[str], filters: list[str]) -> bool:
    """Evaluate inclusion and ordered exclusions for the known publish paths."""
    for path in changed_paths:
        included = False
        for pattern in filters:
            if _publish_pattern_matches(path, pattern.removeprefix("!")):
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
        ([".dockerignore"], False),
        (["backend/rag_solution/services/pipeline_service.py"], True),
        (["backend/docs/example.py", "frontend/src/docs/example.md"], False),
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


def _step(job: str, *, step_id: str | None = None, name: str | None = None) -> dict[str, Any]:
    selector = {"id": step_id} if step_id is not None else {"name": name}
    matches = [step for step in _dev_jobs()[job]["steps"] if all(step.get(k) == v for k, v in selector.items())]
    assert len(matches) == 1, f"Expected one step matching {selector} in {job}"
    return matches[0]


def _git_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, env=_git_env(), text=True).strip()


def _commit(repo: Path) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "test input")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def git_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--template=", "-b", "main")
    _git(repo, "config", "core.hooksPath", os.devnull)
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test fixture")
    (repo / "README.md").write_text("baseline")
    return repo, _commit(repo)


def _classify(
    repo: Path, output: Path, base: str, head: str, event: str = "pull_request"
) -> subprocess.CompletedProcess[str]:
    commands = _step("classify-backend-build", step_id="classify")["run"]
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", commands],
        cwd=repo,
        env={
            **_git_env(),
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
        ([".dockerignore"], False),
        (["backend/Dockerfile.backend"], True),
        (["backend/Dockerfile.backend.dockerignore"], True),
        (["backend/rag_solution/services/pipeline_service.py"], True),
        (["frontend/src/App.tsx", "frontend/package-lock.json"], False),
        ([".devcontainer/devcontainer.json"], True),
        (["docker-compose.dev.yml"], True),
        (["docker-compose.hotreload.yml"], True),
        (["docker-compose-infra.yml"], True),
        (["docker-compose-infra.codespaces.yml"], True),
        (["scripts/infra-compose.sh"], True),
        (["scripts/check-infra-compose.py"], True),
        (["scripts/check-dev-infra.py"], True),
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
    assert heavy["permissions"] == {"contents": "read"}
    assert heavy.get("continue-on-error") not in ("true", "True")
    assert all(step.get("continue-on-error") not in ("true", "True") for step in heavy["steps"])
    gate = jobs["backend-build-verification"]
    assert gate["name"] == "Backend build verification"
    assert set(gate["needs"]) == {"classify-backend-build", "test-dev-environment"}
    assert gate["if"] == "always()"
    assert _step("backend-build-verification", name="Enforce backend build result")["env"] == {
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
    commands = _step("backend-build-verification", name="Enforce backend build result")["run"]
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


@pytest.fixture
def docker_cli(tmp_path: Path) -> tuple[Path, dict[str, str], Path]:
    """Stub the Docker CLI and waits; never start containers in the unit suite."""
    (tmp_path / "docker-compose.dev.yml").touch()
    (tmp_path / "docker-compose-infra.yml").touch()
    (tmp_path / "docker-compose-infra.codespaces.yml").touch()
    (tmp_path / ".env.example").touch()
    (tmp_path / "scripts").mkdir()
    validator = WORKFLOWS.parents[1] / "scripts/check-infra-compose.py"
    if validator.exists():
        shutil.copy2(validator, tmp_path / "scripts/check-infra-compose.py")
    model_env = {}
    for profile, volumes in (
        ("DEFAULT", ("postgres_data", "etcd_data", "rustfs_data", "milvus_data")),
        ("ALL", ("postgres_data", "etcd_data", "rustfs_data", "milvus_data", "redis_data", "mcp_tools")),
    ):
        services = {
            "postgres",
            "rustfs-volume-init",
            "minio",
            "createbuckets",
            "milvus-etcd",
            "milvus-standalone",
            "mlflow-server",
        }
        if profile == "ALL":
            services |= {"redis", "mcp-context-forge"}
        local = {
            "services": {service: {} for service in services},
            "volumes": {key: {"driver_opts": {"o": "bind"}} for key in volumes},
        }
        cloud = {
            "services": local["services"],
            "volumes": {key: {"name": "rag-modulo-codespaces_" + key} for key in volumes},
        }
        model_env[f"LOCAL_{profile}"] = json.dumps(local)
        model_env[f"CLOUD_{profile}"] = json.dumps(cloud)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "docker.log"
    scripts = {
        "docker": """#!/usr/bin/env bash
set -eu
printf '%s\n' "$*" >> "$DOCKER_LOG"
if [[ "$*" == *'docker-compose-infra.yml'* && "$*" == *'config --format json'* ]]; then
  profile=DEFAULT
  [[ "$*" != *'--profile *'* ]] || profile=ALL
  kind=LOCAL
  [[ "$*" != *'docker-compose-infra.codespaces.yml'* ]] || kind=CLOUD
  key="${kind}_${profile}"
  printf '%s\n' "${!key}"
  [[ "$key" != "${FAIL_MODEL:-}" ]] || exit 17
  exit 0
fi
[[ "$1 $2 $3" == 'compose -f docker-compose.dev.yml' ]] || exit 99
shift 3
case "$1" in
  config) printf '%s\n' "${CONFIG_MESSAGE:-}" >&2; exit "${CONFIG_EXIT:-0}" ;;
  up) exit "${UP_EXIT:-0}" ;;
  ps) printf '%s\n' "${PS_OUTPUT-backend}"; exit "${PS_EXIT:-0}" ;;
  logs) echo 'stub diagnostic log' ;;
  exec)
    case "$4" in
      python) echo 'Python 3.12.16'; exit "${PYTHON_EXIT:-0}" ;;
      poetry|make) exit "${OPTIONAL_EXIT:-1}" ;;
      *) exit 99 ;;
    esac ;;
  *) exit 99 ;;
esac
""",
        "sleep": "#!/usr/bin/env bash\nexit 0\n",
        "timeout": '#!/usr/bin/env bash\nshift\nexec "$@"\n',
    }
    for name, script in scripts.items():
        path = bin_dir / name
        path.write_text(script)
        path.chmod(0o755)
    return (
        tmp_path,
        {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "DOCKER_LOG": str(log), **model_env},
        log,
    )


def _run_heavy_step(
    docker_cli: tuple[Path, dict[str, str], Path], name: str, **overrides: str
) -> subprocess.CompletedProcess[str]:
    cwd, env, _ = docker_cli
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", _step("test-dev-environment", name=name)["run"]],
        cwd=cwd,
        env={**env, **overrides},
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )


@pytest.mark.parametrize(
    ("exit_code", "message", "expected"),
    [
        ("0", "WARN: deprecated config", True),
        ("1", "invalid compose configuration", False),
        ("17", "time=now level=error msg=invalid", False),
    ],
)
def test_compose_config_uses_exit_status(
    docker_cli: tuple[Path, dict[str, str], Path], exit_code: str, message: str, expected: bool
) -> None:
    result = _run_heavy_step(
        docker_cli, "Test Docker Compose Configuration", CONFIG_EXIT=exit_code, CONFIG_MESSAGE=message
    )
    assert (result.returncode == 0) == expected, result.stdout + result.stderr
    assert docker_cli[2].read_text().splitlines()[0] == "compose -f docker-compose.dev.yml config --quiet"


@pytest.mark.parametrize(
    ("up_exit", "ps_exit", "services", "expected"),
    [
        ("0", "0", "backend", True),
        ("0", "0", "", False),
        ("0", "0", "backend-worker", False),
        ("0", "0", "backend\nfrontend", False),
        ("0", "1", "backend", False),
        ("1", "0", "backend", False),
    ],
)
def test_backend_startup_requires_exact_running_service(
    docker_cli: tuple[Path, dict[str, str], Path], up_exit: str, ps_exit: str, services: str, expected: bool
) -> None:
    result = _run_heavy_step(docker_cli, "Test Container Startup", UP_EXIT=up_exit, PS_EXIT=ps_exit, PS_OUTPUT=services)
    assert (result.returncode == 0) == expected, result.stdout + result.stderr
    calls = docker_cli[2].read_text().splitlines()
    assert calls[0] == "compose -f docker-compose.dev.yml up -d --no-deps backend"
    if up_exit == "0":
        assert calls[1] == "compose -f docker-compose.dev.yml ps --filter status=running --services backend"
    if expected:
        assert "Backend container is running" in result.stdout
        assert "not an application health test" in result.stdout


def test_python_required_but_poetry_and_make_are_informational(docker_cli: tuple[Path, dict[str, str], Path]) -> None:
    result = _run_heavy_step(docker_cli, "Test Development Tools in Container", PYTHON_EXIT="0", OPTIONAL_EXIT="1")
    assert result.returncode == 0, result.stderr
    assert "Python 3.12.16" in result.stdout
    assert "Poetry" in result.stdout and "Make" in result.stdout and "informational" in result.stdout
    docker_cli[2].unlink()
    result = _run_heavy_step(docker_cli, "Test Development Tools in Container", PYTHON_EXIT="3", OPTIONAL_EXIT="0")
    assert result.returncode != 0
    assert docker_cli[2].read_text().splitlines() == [
        "compose -f docker-compose.dev.yml exec -T backend python --version"
    ]


def test_heavy_config_gate_must_render_both_storage_models_and_profiles(docker_cli):
    result = _run_heavy_step(docker_cli, "Test Docker Compose Configuration")
    assert result.returncode == 0, result.stdout + result.stderr
    commands = docker_cli[2].read_text().splitlines()
    assert len(commands) == 5
    assert sum("docker-compose-infra.codespaces.yml" in call for call in commands) == 2
    assert sum("--profile *" in call for call in commands) == 2


@pytest.mark.parametrize("failure", ["LOCAL_DEFAULT", "CLOUD_DEFAULT", "LOCAL_ALL", "CLOUD_ALL"])
def test_heavy_config_model_command_failure_blocks_gate(docker_cli, failure):
    result = _run_heavy_step(docker_cli, "Test Docker Compose Configuration", FAIL_MODEL=failure)
    assert result.returncode != 0


@pytest.mark.parametrize("defect", ["bind", "name", "services", "model", "missing"])
def test_heavy_config_model_semantic_failure_blocks_gate(docker_cli, defect):
    model = json.loads(docker_cli[1]["CLOUD_ALL"])
    if defect == "bind":
        model["volumes"]["postgres_data"]["driver_opts"] = {"o": "bind"}
    elif defect == "name":
        model["volumes"]["postgres_data"]["name"] = "legacy_postgres_data"
    elif defect == "services":
        model["services"]["postgres"] = {"image": "changed"}
    elif defect == "missing":
        del model["volumes"]["redis_data"]
    output = "not JSON" if defect == "model" else json.dumps(model)
    result = _run_heavy_step(docker_cli, "Test Docker Compose Configuration", CLOUD_ALL=output)
    assert result.returncode != 0
