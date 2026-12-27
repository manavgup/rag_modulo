"""Exercise real local infrastructure gate without Docker or external services."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/check-dev-infra.py"
DUMMY_USER = "local-test-user"
DUMMY_SECRET = "synthetic-secret-test-only"
REQUIRED = ["postgres", "minio", "milvus-etcd", "milvus-standalone", "mlflow-server"]
ProbeWorkspace = tuple[Path, dict[str, str], list[tuple[str, str, dict[str, Any]]]]


@pytest.fixture
def probe(tmp_path: Path) -> Iterator[ProbeWorkspace]:
    """Actual CLI against a stub Compose selector and local HTTP test service."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts/check-dev-infra.py")
    requests: list[tuple[str, str, dict[str, Any]]] = []
    mode_file = tmp_path / "mode"
    mode_file.write_text("good")
    modes = mode_file.read_text

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            mode = modes()
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            authorization = self.headers.get("Authorization", "")
            requests.append((self.path, authorization, payload))
            expected_mlflow = "Basic " + base64.b64encode(f"{DUMMY_USER}:{DUMMY_SECRET}".encode()).decode()
            if self.path == "/v2/vectordb/collections/list":
                status = 200
                body = {"code": 0, "data": []}
                if mode == "milvus-error":
                    body = {"code": 65535, "message": DUMMY_SECRET}
                if mode == "milvus-wrong-auth" or authorization != f"Bearer {DUMMY_USER}:{DUMMY_SECRET}":
                    status = 401
            elif self.path == "/api/2.0/mlflow/experiments/search":
                status = 200
                body = {"experiments": []}
                if mode == "mlflow-denied" or authorization != expected_mlflow:
                    status = 401
                    body = {"message": DUMMY_SECRET}
                if mode == "mlflow-bad-json":
                    body = {"error_code": "INTERNAL_ERROR", "message": DUMMY_SECRET}
            else:
                status = 404
                body = {}
            self.send_response(status)
            result = json.dumps(body).encode()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # Stub at the exact selector entrypoint. Do not call Docker even in the
    # positive case; functional HTTP goes through a disposable loopback server.
    selector = tmp_path / "scripts/infra-compose.sh"
    selector.write_text(f'#!/bin/bash\nexec "{sys.executable}" "{tmp_path / "fake-compose.py"}" "$@"\n')
    stub = tmp_path / "fake-compose.py"
    stub.write_text(
        f"""
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
mode = Path(os.environ["MODE_FILE"]).read_text()
with Path(os.environ["CALL_LOG"]).open("a") as f:
    f.write(json.dumps(args) + "\\n")
required = {REQUIRED!r}
active = required + ["rustfs-volume-init", "createbuckets"]
if mode in ("optional", "optional-failed"):
    active += ["redis", "mcp-context-forge"]
if args == ["config", "--services"]:
    print("\\n".join(active))
elif args == ["config", "--format", "json"]:
    data = {{name: {{}} for name in active}}
    data["mlflow-server"]["environment"] = {{"MLFLOW_TRACKING_USERNAME": {DUMMY_USER!r}, "MLFLOW_TRACKING_PASSWORD": {DUMMY_SECRET!r}}}
    print(json.dumps({{"services": data}}))
elif args == ["config", "--environment"]:
    print("MILVUS_USER={DUMMY_USER}\\nMILVUS_PASSWORD={DUMMY_SECRET}")
elif args == ["up", "-d"]:
    if mode == "compose-failed":
        print("hidden compose output {DUMMY_SECRET}", file=sys.stderr)
        sys.exit(17)
    if mode == "compose-timeout":
        time.sleep(10)
elif args == ["ps", "--all", "--format", "json"]:
    rows = [{{"Service": name, "State": "exited" if name in ("rustfs-volume-init", "createbuckets") else "running", "ExitCode": 0}} for name in active]
    for row in rows:
        if mode == "milvus-exited" and row["Service"] == "milvus-standalone":
            row.update(State="exited", ExitCode=134)
        if mode == "mlflow-exited" and row["Service"] == "mlflow-server":
            row.update(State="exited", ExitCode=1)
        if mode == "initializer-failed" and row["Service"] == "createbuckets":
            row.update(State="exited", ExitCode=5)
    if mode == "missing-service":
        rows = [row for row in rows if row["Service"] != "postgres"]
    print("\\n".join(json.dumps(row) for row in rows))
elif args[:3] == ["exec", "-T", "postgres"]:
    assert '-h postgres' in args[-1] and "SELECT 1" in args[-1] and "PGPASSWORD" in args[-1]
    if mode == "pg-auth":
        print("password authentication failed {DUMMY_SECRET}", file=sys.stderr)
        sys.exit(2)
    if mode == "pg-recovering" and not Path("first-pg-probe").exists():
        Path("first-pg-probe").touch()
        sys.exit(2)
    if mode == "pg-never-ready": sys.exit(2)
    print("not one" if mode == "pg-wrong-result" else "1")
elif args[0] == "run":
    assert "--rm" in args and "--no-deps" in args and "--pull" in args and "never" in args
    assert "list-buckets" in args[-1] and "head-bucket" in args[-1]
    assert "create-bucket" not in args[-1] and "put-object" not in args[-1]
    if mode == "s3-denied":
        print("AccessDenied {DUMMY_SECRET}", file=sys.stderr)
        sys.exit(254)
elif args[0] == "port":
    assert args[1:] in (["milvus-standalone", "19530"], ["mlflow-server", "5000"])
    print("0.0.0.0:" + os.environ["TEST_PORT"])
elif args[:3] == ["exec", "-T", "redis"]:
    print("ERROR" if mode == "optional-failed" else "PONG")
elif args[:3] == ["exec", "-T", "mcp-context-forge"]:
    pass
else:
    sys.exit(99)
"""
    )
    env = dict(
        os.environ,
        MODE_FILE=str(mode_file),
        CALL_LOG=str(tmp_path / "calls.jsonl"),
        TEST_PORT=str(server.server_port),
    )
    try:
        yield tmp_path, env, requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def run_probe(
    probe: ProbeWorkspace, mode: str, start: bool = False, timeout: str = "3"
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    root, env, _ = probe
    Path(env["MODE_FILE"]).write_text(mode)
    result = subprocess.run(
        [
            sys.executable,
            str(root / "scripts/check-dev-infra.py"),
            "--start" if start else "--check",
            "--timeout",
            timeout,
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
    )
    log = Path(env["CALL_LOG"])
    return result, [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.mark.parametrize("start", [False, True])
def test_positive_control_runs_actual_probes(probe: ProbeWorkspace, start: bool) -> None:
    result, calls = run_probe(probe, "good", start)
    assert result.returncode == 0, result.stderr
    assert "Infrastructure ready:" in result.stdout
    assert (["up", "-d"] in calls) is start
    assert any(args[:3] == ["exec", "-T", "postgres"] for args in calls)
    assert any(args[0] == "run" and "createbuckets" in args for args in calls)
    assert probe[2] == [
        ("/v2/vectordb/collections/list", f"Bearer {DUMMY_USER}:{DUMMY_SECRET}", {"dbName": "default"}),
        (
            "/api/2.0/mlflow/experiments/search",
            "Basic " + base64.b64encode(f"{DUMMY_USER}:{DUMMY_SECRET}".encode()).decode(),
            {"max_results": 1},
        ),
    ]
    assert all("redis" not in args and "mcp-context-forge" not in args for args in calls)
    assert DUMMY_SECRET not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("milvus-exited", "milvus-standalone: exited, exit 134"),
        ("mlflow-exited", "mlflow-server: exited, exit 1"),
        ("initializer-failed", "createbuckets: exited, exit 5"),
        ("missing-service", "postgres: missing"),
        ("pg-auth", "Postgres authenticated SELECT 1: authentication rejected"),
        ("pg-wrong-result", "Postgres authenticated SELECT 1: unexpected result"),
        ("s3-denied", "S3 authenticated list-buckets/head-bucket: authentication rejected"),
        ("milvus-error", "Milvus list collections: API did not return successful collection data"),
        ("milvus-wrong-auth", "milvus-standalone: HTTP 401"),
        ("mlflow-denied", "mlflow-server: HTTP 401"),
        ("mlflow-bad-json", "MLflow search experiments: missing experiment list"),
        ("optional-failed", "Optional Redis PING: invalid response"),
    ],
)
def test_each_real_failure_is_not_ready(probe: ProbeWorkspace, mode: str, reason: str) -> None:
    result, calls = run_probe(probe, mode)
    assert result.returncode == 1
    assert "Infrastructure ready:" not in result.stdout
    assert reason in result.stderr
    assert DUMMY_SECRET not in result.stdout + result.stderr
    assert ["up", "-d"] not in calls
    if mode == "mlflow-denied":
        # No bypass or alternative admin credentials.
        assert len([req for req in probe[2] if req[0].endswith("experiments/search")]) == 1


def test_optional_profile_required_only_when_enabled(probe: ProbeWorkspace) -> None:
    result, calls = run_probe(probe, "optional")
    assert result.returncode == 0, result.stderr
    assert "Optional MCP/Redis health passed." in result.stdout
    assert any(args[:3] == ["exec", "-T", "redis"] for args in calls)
    assert any(args[:3] == ["exec", "-T", "mcp-context-forge"] for args in calls)


@pytest.mark.parametrize(
    ("mode", "reason"),
    [("compose-failed", "Compose startup: exit 17"), ("compose-timeout", "Compose startup: timed out")],
)
def test_start_failure_never_falls_back_or_claims_success(probe: ProbeWorkspace, mode: str, reason: str) -> None:
    result, calls = run_probe(probe, mode, start=True, timeout="1")
    assert result.returncode == 1
    assert reason in result.stderr
    assert "Infrastructure ready:" not in result.stdout
    assert calls.count(["up", "-d"]) == 1
    assert not any(args[0] in ("start", "restart", "down") for args in calls)
    assert DUMMY_SECRET not in result.stdout + result.stderr


@pytest.mark.parametrize("entrypoint", ["post-start", "local-dev-infra", "local-dev-backend", "local-dev-all"])
def test_real_entrypoint_propagates_failed_readiness(probe: ProbeWorkspace, entrypoint: str) -> None:
    """Run the real Makefile or lifecycle command; a crashed service is not ready."""
    root, env, _ = probe
    Path(env["MODE_FILE"]).write_text("milvus-exited")
    shutil.copy(ROOT / "Makefile", root / "Makefile")
    fake_bin = root / "bin"
    fake_bin.mkdir()
    (fake_bin / "python3.12").symlink_to(sys.executable)
    docker = fake_bin / "docker"
    docker.write_text("#!/bin/sh\ncase \"$*\" in 'compose version'|'buildx version') exit 0 ;; *) exit 91 ;; esac\n")
    docker.chmod(0o755)
    # A preexisting venv avoids unrelated dependency installation. If these
    # commands run after a failed gate the test records an unexpected launch.
    (root / ".venv/bin").mkdir(parents=True)
    (root / ".venv/bin/activate").touch()
    for app in ("poetry", "npm"):
        stub = fake_bin / app
        version = '[ "$1" = "--version" ] && { echo "Poetry (version 2.5.3)"; exit 0; }\n' if app == "poetry" else ""
        stub.write_text(f"#!/bin/sh\n{version}echo unexpected-app-launch >> launched-apps\nexit 92\n")
        stub.chmod(0o755)
    env = dict(env, CODESPACES="true", PATH=f"{fake_bin}:{env['PATH']}")
    if entrypoint == "post-start":
        devcontainer = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
        command = ["bash", "-c", devcontainer["postStartCommand"]]
        assert "Codespace Ready!" not in devcontainer["postAttachCommand"]
    else:
        command = ["make", entrypoint]
    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, check=False, timeout=15)
    assert result.returncode != 0
    assert "milvus-standalone: exited, exit 134" in result.stderr
    assert "Infrastructure ready" not in result.stdout
    assert "Local development environment running" not in result.stdout
    assert not (root / "launched-apps").exists()
    assert not (root / ".dev-pids").exists()
    calls = [json.loads(line) for line in Path(env["CALL_LOG"]).read_text().splitlines()]
    assert (["up", "-d"] in calls) == (entrypoint != "local-dev-backend")


def test_start_waits_for_functional_probe_then_recovers(probe: ProbeWorkspace) -> None:
    result, calls = run_probe(probe, "pg-recovering", start=True, timeout="5")
    assert result.returncode == 0, result.stderr
    assert "Waiting for infrastructure: Postgres authenticated SELECT 1: exit 2" in result.stderr
    assert calls.count(["up", "-d"]) == 1
    assert sum(args[:3] == ["exec", "-T", "postgres"] for args in calls) == 2
    assert "Infrastructure ready:" in result.stdout


def test_start_deadline_preserves_failed_probe_diagnostic(probe: ProbeWorkspace) -> None:
    result, calls = run_probe(probe, "pg-never-ready", start=True, timeout="1.5")
    assert result.returncode == 1
    assert "deadline exceeded while waiting for Postgres authenticated SELECT 1: exit 2" in result.stderr
    assert calls.count(["up", "-d"]) == 1
    assert "Infrastructure ready:" not in result.stdout


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("missing-compose", "Docker Compose V2 not found. Install docker-compose-plugin."),
        ("old-compose", "Codespaces requires Docker Compose >= 2.24.4"),
        ("legacy-storage", "Back up correlated infrastructure data"),
        ("foreign-container", "Back up correlated infrastructure data"),
    ],
)
def test_actual_selector_preserves_startup_guard_diagnostics(tmp_path: Path, mode: str, expected: str) -> None:
    """Run the real Make, gate and storage selector together; never start Docker."""
    (tmp_path / "scripts").mkdir()
    for name in ("scripts/infra-compose.sh", "scripts/check-dev-infra.py", "Makefile"):
        shutil.copy2(ROOT / name, tmp_path / name)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "python3.12").symlink_to(sys.executable)
    docker = fake_bin / "docker"
    docker.write_text(
        f"#!{sys.executable}\n"
        + """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
mode = os.environ["GUARD_MODE"]
if args in (["compose", "version"], ["buildx", "version"]):
    sys.exit(0)
if args == ["compose", "version", "--short"]:
    if mode == "missing-compose":
        sys.exit(1)
    print("2.24.3" if mode == "old-compose" else "2.40.3")
elif args[:1] == ["ps"]:
    if mode == "foreign-container":
        print("legacy-postgres-1|some-legacy-project|postgres")
elif args[:1] == ["compose"]:
    required = ["postgres", "minio", "milvus-etcd", "milvus-standalone", "mlflow-server",
                "rustfs-volume-init", "createbuckets"]
    if args[-2:] == ["config", "--services"]:
        print("\\n".join(required))
    elif args[-3:] == ["config", "--format", "json"]:
        print(json.dumps({"services": {name: {} for name in required}}))
    elif args[-2:] == ["config", "--environment"]:
        print("")
    else:
        Path("unexpected-docker-operation").touch()
        sys.exit(91)
else:
    Path("unexpected-docker-operation").touch()
    sys.exit(92)
"""
    )
    docker.chmod(0o755)
    if mode == "legacy-storage":
        legacy = tmp_path / "volumes/postgres"
        legacy.mkdir(parents=True)
        (legacy / "keep").write_text("data")
    result = subprocess.run(
        ["make", "local-dev-infra"],
        cwd=tmp_path,
        env=dict(os.environ, CODESPACES="true", PATH=f"{fake_bin}:{os.environ['PATH']}", GUARD_MODE=mode),
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode != 0
    assert expected in result.stderr
    assert "Infrastructure ready:" not in result.stdout
    assert not (tmp_path / "unexpected-docker-operation").exists()
    if mode == "legacy-storage":
        assert (tmp_path / "volumes/postgres/keep").read_text() == "data"
