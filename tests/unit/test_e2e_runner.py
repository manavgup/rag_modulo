"""Exercise the real isolated E2E entry point via recording CLI doubles."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "scripts/run-e2e.sh"


@pytest.fixture
def cli(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """Stub only external Docker/Poetry CLI; execute the real XML gate."""
    stub = (
        f"#!{sys.executable}\n"
        + """import json, os, pathlib, sys
program = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ['CALLS'], 'a') as log:
    print(json.dumps([program, args, os.getenv('E2E_BASE_URL')]), file=log)
fail = os.environ.get('FAIL', '')
if program == 'docker':
    if 'up' in args and fail == 'up':
        sys.exit(31)
    if 'port' in args:
        print('0.0.0.0:8000' if fail == 'port' else '127.0.0.1:41321')
    if 'down' in args and fail == 'down':
        sys.exit(32)
    if args[:2] == ['volume', 'ls'] and fail == 'leftovers':
        if pathlib.Path(os.environ['CALLS']).read_text().count('"down"'):
            print('leftover-volume')
elif program == 'poetry':
    if args[:2] == ['run', 'pytest']:
        path = pathlib.Path(next(x.split('=', 1)[1] for x in args if x.startswith('--junitxml=')))
        if fail == 'pytest':
            sys.exit(33)
        case = '<testcase><skipped/></testcase>' if fail == 'skip' else '<testcase/>'
        path.write_text('<testsuite>' + case + '</testsuite>')
    elif args[:2] == ['run', 'python']:
        os.execv(sys.executable, [sys.executable, *args[2:]])
"""
    )
    for program in ("docker", "poetry"):
        path = tmp_path / program
        path.write_text(stub)
        path.chmod(0o700)
    log = tmp_path / "calls"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(log),
        "E2E_ARTIFACT_DIR": str(tmp_path),
    }
    return log, env


def test_e2e_compose_has_only_ephemeral_loopback_http() -> None:
    config = yaml.safe_load((ROOT / "docker-compose-e2e.yml").read_text())
    services = config["services"]
    assert not any("container_name" in service or "env_file" in service for service in services.values())
    assert not any(service.get("ports") for key, service in services.items() if key != "backend-e2e")
    backend = services["backend-e2e"]
    assert backend["ports"] == ["127.0.0.1::8000"]
    assert backend["build"]["dockerfile"] == "backend/Dockerfile.backend"
    assert backend["healthcheck"]["test"] == ["CMD", "python", "healthcheck.py"]
    assert backend["environment"]["COLLECTIONDB_HOST"] == "postgres-e2e"
    assert backend["environment"]["COLLECTIONDB_NAME"] == "e2e_rag_db"
    assert all(not v for v in config["volumes"].values())
    assert "${" not in (ROOT / "docker-compose-e2e.yml").read_text()
    assert not any(argument == "env" for argument in backend["command"])


@pytest.mark.parametrize(
    ("failure", "code"), [("", 0), ("up", 31), ("port", 1), ("pytest", 33), ("skip", 1), ("down", 32), ("leftovers", 1)]
)
def test_e2e_runner_real_exit_and_cleanup(cli: tuple[Path, dict[str, str]], failure: str, code: int) -> None:
    log, env = cli
    result = subprocess.run(
        ["bash", str(RUNNER)],
        cwd=log.parent,
        env={**env, "FAIL": failure},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == code, result.stdout + result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    docker = [args for program, args, _ in calls if program == "docker" and "--project-name" in args]
    names = {args[args.index("--project-name") + 1] for args in docker}
    assert len(names) == 1
    project = names.pop()
    assert project.startswith("rag-e2e-")
    assert all(args[args.index("--env-file") + 1] == "/dev/null" for args in docker)
    assert all(args[args.index("-f") + 1] == str(ROOT / "docker-compose-e2e.yml") for args in docker)
    assert any("down" in args and "--volumes" in args for args in docker)
    assert ("E2E tests passed and isolated project removed" in result.stdout) == (not failure)
    pytest_calls = [
        args
        for program, args, url in calls
        if program == "poetry" and args[:2] == ["run", "pytest"] and url == "http://127.0.0.1:41321"
    ]
    if failure in ("up", "port"):
        assert not pytest_calls
    else:
        assert len(pytest_calls) == 1
        assert "--noconftest" in pytest_calls[0]
        assert "tests/e2e_http" in pytest_calls[0]
        assert "-n" not in pytest_calls[0]
    if failure in ("", "skip", "down", "leftovers"):
        assert (log.parent / "e2e-junit.xml").exists()
