"""Codespaces must isolate infrastructure storage without discarding legacy data."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
BASE = "docker-compose-infra.yml"
OVERRIDE = "docker-compose-infra.codespaces.yml"
SELECTOR = "scripts/infra-compose.sh"
PROJECT = "rag-modulo-codespaces"
VOLUMES = {
    "postgres_data": "postgres",
    "etcd_data": "etcd",
    "rustfs_data": "rustfs",
    "milvus_data": "milvus",
    "redis_data": "redis",
    "mcp_tools": "mcp_tools",
}


@pytest.fixture
def workspace(tmp_path):
    """Copy the real entry points; record Docker calls without touching any daemon."""
    for name in (BASE, OVERRIDE, SELECTOR, "Makefile", ".devcontainer/devcontainer.json"):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if (ROOT / name).exists():
            shutil.copy2(ROOT / name, target)
    (tmp_path / "scripts/check-dev-infra.py").write_text(
        "# Storage-only fixture: verify actual Compose selector startup.\n"
        "# Functional readiness is tested separately by test_dev_infra_readiness.py.\n"
        "import subprocess, sys\n"
        'assert sys.argv[1:] == ["--start"]\n'
        'result = subprocess.run(["bash", "scripts/infra-compose.sh", "up", "-d"], check=False)\n'
        "if result.returncode:\n"
        '    print(f"Compose startup: exit {result.returncode}", file=sys.stderr)\n'
        "    sys.exit(1)\n"
    )
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "args = sys.argv[1:]\n"
        "with Path('docker-calls.jsonl').open('a') as f: f.write(json.dumps(args) + '\\n')\n"
        "if args == ['compose', 'version', '--short']: print(os.environ.get('TEST_COMPOSE_VERSION', '2.40.3')); sys.exit(int(os.environ.get('TEST_VERSION_EXIT', '0')))\n"
        "if args[:1] == ['ps']:\n"
        "    rows = os.environ.get('TEST_CONTAINERS', '')\n"
        "    if '|' not in args[-1]: rows = rows.replace('|', ' ')\n"
        "    print(os.environ.get('TEST_RAW_CONTAINERS', rows)); sys.exit(int(os.environ.get('TEST_PS_EXIT', '0')))\n"
        "if args[:2] == ['volume', 'ls']: print(os.environ.get('TEST_VOLUMES', '')); sys.exit(int(os.environ.get('TEST_VOLUME_LS_EXIT', '0')))\n"
        "if args[:2] == ['volume', 'inspect']:\n"
        "    key = args[-1].removeprefix('rag-modulo-codespaces_')\n"
        "    specs = json.loads(os.environ.get('TEST_SPECS', '{}'))\n"
        "    print(specs.get(args[-1], os.environ.get('TEST_SPEC', 'local|null|rag-modulo-codespaces|' + key))); sys.exit(int(os.environ.get('TEST_VOLUME_INSPECT_EXIT', '0')))\n"
        "if args[:1] == ['compose'] and 'up' in args: sys.exit(int(os.environ.get('TEST_UP_EXIT', '0')))\n"
    )
    docker.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "CODESPACES": "true",
        "PWD": str(tmp_path),
    }
    return tmp_path, env


def run(workspace, *command, **environment):
    path, env = workspace
    return subprocess.run(
        command, cwd=path, env={**env, **environment}, capture_output=True, text=True, check=False, timeout=20
    )


def calls(workspace):
    path, _ = workspace
    log = path / "docker-calls.jsonl"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def compose_calls(workspace, operation):
    return [c for c in calls(workspace) if c[:1] == ["compose"] and operation in c]


def test_override_resets_every_bind_without_changing_service_config():
    """Official Compose reset tags remove driver options rather than merging them."""
    base = yaml.safe_load((ROOT / BASE).read_text())
    assert set(base["volumes"]) == set(VOLUMES)
    assert all(v["driver_opts"]["o"] == "bind" for v in base["volumes"].values())
    document = yaml.compose((ROOT / OVERRIDE).read_text())
    assert len(document.value) == 1 and document.value[0][0].value == "volumes"
    override = document.value[0][1]
    assert {key.value for key, _ in override.value} == set(VOLUMES)
    for _, volume in override.value:
        assert len(volume.value) == 1
        key, value = volume.value[0]
        assert key.value == "driver_opts"
        assert value.tag == "!reset" and value.value == "null"


@pytest.mark.parametrize("operation", ["up", "start", "ps", "logs", "down", "config"])
def test_selector_uses_distinct_project_and_only_codespaces_override(workspace, operation):
    result = run(workspace, "bash", SELECTOR, operation)
    assert result.returncode == 0, result.stderr
    assert compose_calls(workspace, operation) == [
        ["compose", "-p", PROJECT, "-f", BASE, "-f", OVERRIDE, operation],
    ]
    result = run(workspace, "bash", SELECTOR, operation, CODESPACES="false")
    assert result.returncode == 0, result.stderr
    assert compose_calls(workspace, operation)[-1] == ["compose", "-f", BASE, operation]


@pytest.mark.parametrize("directory", [*VOLUMES.values(), "minio"])
def test_legacy_data_blocks_new_project_and_remains_untouched(workspace, directory):
    path, _ = workspace
    folder = path / "volumes" / directory
    folder.mkdir(parents=True)
    marker = folder / ".existing-data"
    marker.write_text("preserve")
    folder.chmod(0o750)
    result = run(workspace, "bash", SELECTOR, "up", "-d")
    assert result.returncode != 0 and str(folder.relative_to(path)) in result.stderr
    assert "back up" in result.stderr.lower()
    assert marker.read_text() == "preserve" and folder.stat().st_mode & 0o777 == 0o750
    assert not compose_calls(workspace, "up")


@pytest.mark.parametrize("name", ["minio", "milvus-etcd", "milvus-standalone", "redis", "mcp-context-forge"])
def test_existing_container_other_project_blocks_start(workspace, name):
    result = run(workspace, "bash", SELECTOR, "up", "-d", TEST_CONTAINERS=f"{name}|rag_modulo|")
    assert result.returncode != 0 and name in result.stderr
    assert not compose_calls(workspace, "up")


def test_same_project_managed_storage_is_reused_not_replaced(workspace):
    result = run(
        workspace,
        "bash",
        SELECTOR,
        "up",
        "-d",
        TEST_CONTAINERS=f"minio|{PROJECT}|minio",
        TEST_VOLUMES=f"{PROJECT}_postgres_data",
        TEST_SPEC=f"local|null|{PROJECT}|postgres_data",
    )
    assert result.returncode == 0, result.stderr
    assert compose_calls(workspace, "up")
    assert not any("rm" in call for call in calls(workspace))
    result = run(
        workspace,
        "bash",
        SELECTOR,
        "start",
        TEST_VOLUMES=f"{PROJECT}_postgres_data",
        TEST_SPEC=f'local|{{"o":"bind","device":"/old/path","type":"none"}}|{PROJECT}|postgres_data',
    )
    assert result.returncode != 0 and "postgres_data" in result.stderr
    assert not compose_calls(workspace, "start")


def test_actual_codespaces_hook_uses_managed_volumes_and_propagates_failure(workspace):
    path, _ = workspace
    config = json.loads((path / ".devcontainer/devcontainer.json").read_text())
    result = run(workspace, *shlex.split(config["postStartCommand"]), TEST_UP_EXIT="37")
    assert result.returncode != 0 and "Compose startup: exit 37" in result.stderr, result.stdout + result.stderr
    assert compose_calls(workspace, "up")[-1] == [
        "compose",
        "-p",
        PROJECT,
        "-f",
        BASE,
        "-f",
        OVERRIDE,
        "up",
        "-d",
    ]
    assert not (path / "volumes").exists()
    assert "Infrastructure containers started" not in result.stdout


def test_make_codespaces_start_does_not_skip_foreign_etcd_or_fallback(workspace):
    result = run(workspace, "make", "local-dev-infra", TEST_CONTAINERS="milvus-etcd|rag_modulo|milvus-etcd")
    assert result.returncode != 0 and "milvus-etcd" in result.stderr
    assert not compose_calls(workspace, "up")
    result = run(workspace, "make", "local-dev-infra", TEST_UP_EXIT="37")
    assert result.returncode != 0
    assert compose_calls(workspace, "up")
    assert not compose_calls(workspace, "start")


@pytest.mark.parametrize("legacy_kind", ["file", "symlink"])
def test_legacy_non_directory_path_is_rejected(workspace, legacy_kind):
    path, _ = workspace
    (path / "volumes").mkdir()
    legacy = path / "volumes" / "postgres"
    if legacy_kind == "file":
        legacy.write_text("do not delete")
    else:
        legacy.symlink_to(path / "does-not-exist")
    result = run(workspace, "bash", SELECTOR, "up")
    assert result.returncode != 0 and "volumes/postgres" in result.stderr
    assert not compose_calls(workspace, "up")


def test_unowned_or_nonlocal_managed_volume_is_rejected(workspace):
    for spec in ("local|null||", f"foreign|null|{PROJECT}|postgres_data", f"local|null|{PROJECT}|wrong_key"):
        result = run(workspace, "bash", SELECTOR, "up", TEST_VOLUMES=f"{PROJECT}_postgres_data", TEST_SPEC=spec)
        assert result.returncode != 0 and "postgres_data" in result.stderr
    assert not compose_calls(workspace, "up")


def test_legacy_project_scoped_postgres_container_is_rejected(workspace):
    path, _ = workspace
    result = run(workspace, "bash", SELECTOR, "up", TEST_CONTAINERS=f"{path.name}-postgres-1|{path.name}|postgres")
    assert result.returncode != 0 and "postgres-1" in result.stderr
    assert not compose_calls(workspace, "up")


def test_real_compose_config_parser_when_available():
    """Render the *actual* Compose model; do not require a running daemon."""
    binary = os.environ.get("COMPOSE_TEST_BINARY")
    command = [binary] if binary else ["docker", "compose"]
    if not binary and not shutil.which("docker"):
        pytest.skip("Docker Compose executable not available")
    version = subprocess.run([*command, "version"], capture_output=True, text=True, check=False, timeout=10)
    if version.returncode != 0:
        pytest.skip("Docker Compose v2 executable not available")
    validator = [sys.executable, "scripts/check-infra-compose.py"]
    if binary:
        validator.extend(["--compose-binary", binary])
    subprocess.run(validator, cwd=ROOT, check=True, timeout=120)


@pytest.mark.parametrize("project", ["rag-modulo", "rag-modulo-dev", "rag-modulo-hotreload", "custom-from-env"])
@pytest.mark.parametrize("service", ["postgres", "mlflow-server"])
def test_legacy_compose_project_variant_without_fixed_services_is_rejected(workspace, project, service):
    result = run(workspace, "bash", SELECTOR, "up", TEST_CONTAINERS=f"{project}-{service}-1|{project}|{service}")
    assert result.returncode != 0 and f"{project}-{service}-1" in result.stderr
    assert not compose_calls(workspace, "up")


@pytest.mark.parametrize("version", ["2.24.3", "v2.23.9", "1.29.2", "unknown"])
def test_unsupported_compose_fails_closed_before_startup(workspace, version):
    result = run(workspace, "bash", SELECTOR, "up", TEST_COMPOSE_VERSION=version)
    assert result.returncode != 0 and "2.24.4" in result.stderr
    assert not compose_calls(workspace, "up")


@pytest.mark.parametrize("version", ["2.24.4", "v2.40.3", "2.40.3-desktop.1", "5.0.0"])
def test_supported_compose_versions(workspace, version):
    result = run(workspace, "bash", SELECTOR, "up", TEST_COMPOSE_VERSION=version)
    assert result.returncode == 0, result.stderr
    assert compose_calls(workspace, "up")


@pytest.mark.parametrize("codespaces", ["true", "false"])
def test_missing_compose_clear_diagnostic(workspace, codespaces):
    result = run(workspace, "bash", SELECTOR, "up", CODESPACES=codespaces, TEST_VERSION_EXIT="1")
    assert result.returncode != 0 and "Docker Compose V2 not found" in result.stderr
    assert not compose_calls(workspace, "up")


@pytest.mark.parametrize("service", ["postgres", "mlflow-server"])
def test_missing_owner_does_not_hide_foreign_infrastructure_service(workspace, service):
    result = run(workspace, "bash", SELECTOR, "up", TEST_CONTAINERS=f"unowned-{service}||{service}")
    assert result.returncode != 0 and f"unowned-{service}" in result.stderr
    assert not compose_calls(workspace, "up")


def test_malformed_container_listing_blocks_start(workspace):
    result = run(workspace, "bash", SELECTOR, "up", TEST_RAW_CONTAINERS="malformed|too|many|fields")
    assert result.returncode != 0 and "malformed" in result.stderr.lower()
    assert not compose_calls(workspace, "up")


@pytest.mark.parametrize("flag", ["-p", "--project-name", "-f", "--file", "--profile"])
def test_codespaces_selector_rejects_global_compose_flags(workspace, flag):
    result = run(workspace, "bash", SELECTOR, flag, "foreign", "up")
    assert result.returncode != 0 and not compose_calls(workspace, "up")


@pytest.mark.parametrize("failure", ["TEST_PS_EXIT", "TEST_VOLUME_LS_EXIT", "TEST_VOLUME_INSPECT_EXIT"])
def test_daemon_query_failure_does_not_launch_compose(workspace, failure):
    result = run(workspace, "bash", SELECTOR, "up", TEST_VOLUMES=f"{PROJECT}_postgres_data", **{failure: "17"})
    assert result.returncode != 0 and not compose_calls(workspace, "up")


def test_local_dev_all_does_not_launch_processes_after_storage_guard_failure(workspace):
    path, _ = workspace
    (path / ".venv/bin").mkdir(parents=True)
    (path / ".venv/bin/activate").touch()
    (path / "frontend").mkdir()
    (path / "volumes/postgres").mkdir(parents=True)
    (path / "volumes/postgres/legacy").write_text("keep")
    for name in ("poetry", "npm", "sleep"):
        stub = path / "bin" / name
        version = '[ "$1" = "--version" ] && { echo "Poetry (version 2.5.3)"; exit 0; }\n' if name == "poetry" else ""
        stub.write_text(f"#!/bin/sh\n{version}echo {name} >> '{path / 'processes-started'}'\n")
        stub.chmod(0o700)
    result = run(workspace, "make", "local-dev-all")
    assert result.returncode != 0 and "legacy data" in result.stderr
    assert not (path / "processes-started").exists()
    assert not (path / ".dev-pids").exists()
    assert not compose_calls(workspace, "up")


@pytest.mark.parametrize(
    "entry", ["minio|legacy-alt|minio", "legacy-postgres-1|legacy-alt|postgres", "unowned-mlflow||mlflow-server"]
)
def test_down_refuses_foreign_infra_without_stopping_it(workspace, entry):
    result = run(workspace, "bash", SELECTOR, "down", TEST_CONTAINERS=entry)
    assert result.returncode != 0 and entry.split("|")[0] in result.stderr
    assert "foreign" in result.stderr.lower() or "unknown Compose project" in result.stderr
    assert not compose_calls(workspace, "down")
    assert "docker compose -p <verified-legacy-project> -f docker-compose-infra.yml down" in result.stderr
    assert "stopped" in result.stderr and "removed" in result.stderr
    assert "No data was deleted or migrated" in result.stderr
    if entry.split("|")[1]:
        assert entry.split("|")[1] in result.stderr


def test_actual_make_stop_does_not_claim_success_with_legacy_containers(workspace):
    result = run(workspace, "make", "local-dev-stop", TEST_CONTAINERS="old-postgres-1|custom-legacy|postgres")
    assert result.returncode != 0 and "custom-legacy" in result.stderr
    assert "Local development stopped" not in result.stdout
    assert not compose_calls(workspace, "down")


def test_down_stops_managed_stack_without_requiring_empty_legacy_data(workspace):
    path, _ = workspace
    legacy = path / "volumes/postgres"
    legacy.mkdir(parents=True)
    marker = legacy / ".keep"
    marker.write_text("preserve")
    result = run(workspace, "make", "local-dev-stop", TEST_CONTAINERS=f"minio|{PROJECT}|minio")
    assert result.returncode == 0 and "Local development stopped" in result.stdout
    assert compose_calls(workspace, "down") == [["compose", "-p", PROJECT, "-f", BASE, "-f", OVERRIDE, "down"]]
    assert marker.read_text() == "preserve"
    assert not any(call[:1] == ["volume"] for call in calls(workspace))


def test_down_daemon_query_failure_is_not_success(workspace):
    result = run(workspace, "make", "local-dev-stop", TEST_PS_EXIT="17")
    assert result.returncode != 0 and "Local development stopped" not in result.stdout
    assert not compose_calls(workspace, "down")


@pytest.mark.parametrize(
    "flag", ["-v", "--volumes", "--volumes=true", "--volumes=false", "-v=true", "-vr", "-rv", "-vt10", "-tv"]
)
def test_managed_down_rejects_volume_deletion_flags_preserves_local_parity(workspace, flag):
    result = run(workspace, "bash", SELECTOR, "down", flag)
    assert result.returncode != 0 and "volume" in result.stderr.lower()
    assert not compose_calls(workspace, "down")
    result = run(workspace, "bash", SELECTOR, "down", flag, CODESPACES="false")
    assert result.returncode == 0, result.stderr
    assert compose_calls(workspace, "down") == [["compose", "-f", BASE, "down", flag]]


def test_managed_down_preserves_nondestructive_options(workspace):
    for flags in (("--remove-orphans", "-t", "10"), ("--timeout=15",)):
        result = run(workspace, "bash", SELECTOR, "down", *flags)
        assert result.returncode == 0, result.stderr
        assert compose_calls(workspace, "down")[-1][-len(flags) :] == list(flags)


@pytest.mark.parametrize("command", ["up", "start", "restart", "run", "create", "scale"])
def test_every_start_like_command_guards_legacy_data(workspace, command):
    path, _ = workspace
    legacy = path / "volumes/postgres"
    legacy.mkdir(parents=True)
    marker = legacy / ".keep"
    marker.write_text("preserve")
    result = run(workspace, "bash", SELECTOR, command)
    assert result.returncode != 0 and "legacy data" in result.stderr
    assert marker.read_text() == "preserve"
    assert not compose_calls(workspace, command)


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_parent_volumes_path_must_be_ordinary_directory(workspace, kind):
    path, _ = workspace
    volumes = path / "volumes"
    if kind == "file":
        volumes.write_text("keep")
    else:
        target = path / "external"
        target.mkdir()
        (target / "marker").write_text("keep")
        volumes.symlink_to(target)
    result = run(workspace, "bash", SELECTOR, "up")
    assert result.returncode != 0 and "volumes is not an ordinary directory" in result.stderr
    assert not compose_calls(workspace, "up")
    if kind == "file":
        assert volumes.read_text() == "keep"
    else:
        assert volumes.is_symlink() and (target / "marker").read_text() == "keep"


def test_failed_find_blocks_start_deterministically(workspace):
    path, _ = workspace
    (path / "volumes/postgres").mkdir(parents=True)
    stub = path / "bin/find"
    stub.write_text("#!/bin/sh\nexit 17\n")
    stub.chmod(0o700)
    result = run(workspace, "bash", SELECTOR, "up")
    assert result.returncode != 0 and "cannot inspect volumes/postgres" in result.stderr
    assert not compose_calls(workspace, "up")


def test_all_managed_volume_names_are_inspected(workspace):
    names = [f"{PROJECT}_{key}" for key in VOLUMES]
    result = run(workspace, "bash", SELECTOR, "up", TEST_VOLUMES="\n".join([*names, f"{PROJECT}_postgres_data_other"]))
    assert result.returncode == 0, result.stderr
    inspected = [call[-1] for call in calls(workspace) if call[:2] == ["volume", "inspect"]]
    assert inspected == names


@pytest.mark.parametrize("key", list(VOLUMES))
def test_any_wrong_managed_volume_blocks_start(workspace, key):
    names = [f"{PROJECT}_{volume}" for volume in VOLUMES]
    bad_name = f"{PROJECT}_{key}"
    specs = {bad_name: f'local|{{"o":"bind","device":"/old/path","type":"none"}}|{PROJECT}|{key}'}
    result = run(workspace, "bash", SELECTOR, "up", TEST_VOLUMES="\n".join(names), TEST_SPECS=json.dumps(specs))
    assert result.returncode != 0 and bad_name in result.stderr
    assert not compose_calls(workspace, "up")
