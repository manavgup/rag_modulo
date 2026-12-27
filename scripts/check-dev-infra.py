#!/usr/bin/env python3
"""Bounded, read-only readiness checks for the canonical local infrastructure.

Use the same Compose selector as development startup; never repair volumes,
create buckets or modify application records here.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["bash", str(ROOT / "scripts/infra-compose.sh")]
REQUIRED = ("postgres", "minio", "milvus-etcd", "milvus-standalone", "mlflow-server")
INITIALIZERS = ("rustfs-volume-init", "createbuckets")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
COMPOSE_PREREQUISITE_ERRORS = {
    "ERROR: Docker Compose V2 not found. Install docker-compose-plugin.",
    "ERROR: Codespaces requires Docker Compose >= 2.24.4 (cannot determine installed version).",
    "ERROR: Codespaces requires Docker Compose >= 2.24.4 for managed infrastructure volumes.",
}
DEFAULT_START_TIMEOUT = 180
DEFAULT_CHECK_TIMEOUT = 30

SQL_PROBE = """
: "${POSTGRES_PASSWORD:?missing PostgreSQL password}"
PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=5 PGOPTIONS="-c statement_timeout=5000" \
    psql -X -w -qAt -h postgres -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    -v ON_ERROR_STOP=1 -c 'SELECT 1'
"""
# Reuse the pinned AWS CLI image and effective credentials from the existing
# initializer. No create, upload or delete operations are performed.
S3_PROBE = """
: "${AWS_ACCESS_KEY_ID:?missing S3 access key}"
: "${AWS_SECRET_ACCESS_KEY:?missing S3 secret key}"
export AWS_MAX_ATTEMPTS=1
aws --endpoint-url "$S3_ENDPOINT" --cli-connect-timeout 5 --cli-read-timeout 5 \
    s3api list-buckets >/dev/null
aws --endpoint-url "$S3_ENDPOINT" --cli-connect-timeout 5 --cli-read-timeout 5 \
    s3api head-bucket --bucket "$S3_BUCKET"
"""


class ReadinessError(RuntimeError):
    """A public, credential-free diagnostic for a failed readiness probe."""

    def __init__(self, message: str, *, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


def remaining(deadline: float) -> float:
    """Return a positive remaining budget or fail without claiming readiness."""
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise ReadinessError("readiness deadline exceeded", fatal=True)
    return seconds


def compose(args: list[str], label: str, deadline: float, *, limit: float = 15) -> str:
    """Invoke the selected project, keeping raw output (which may hold secrets) private."""
    try:
        result = subprocess.run(
            [*COMPOSE, *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=min(limit, remaining(deadline)),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ReadinessError(f"{label}: timed out") from exc
    except OSError as exc:
        raise ReadinessError(f"{label}: Compose command unavailable", fatal=True) from exc
    if result.returncode != 0:
        # Classify known authentication errors without echoing exception bodies,
        # interpolated Compose config, passwords, SQL URIs or remote output.
        # Forward only the canonical selector's deliberately credential-free
        # storage safety message; arbitrary Compose output remains private.
        for line in result.stderr.splitlines():
            if line in COMPOSE_PREREQUISITE_ERRORS:
                raise ReadinessError(f"{label}: {line}", fatal=True)
            if line.startswith("Codespaces infrastructure storage guard: ") and line.endswith(
                "No data was deleted or migrated."
            ):
                raise ReadinessError(
                    f"{label}: {line} Back up correlated infrastructure data before moving or migrating it; "
                    "stop only the verified legacy Compose project without volume removal, or use a clean isolated Codespace",
                    fatal=True,
                )
        unauthorized = any(
            phrase in result.stderr.lower()
            for phrase in (
                "accessdenied",
                "invalidaccesskeyid",
                "signaturedoesnotmatch",
                "password authentication failed",
            )
        )
        category = "authentication rejected" if unauthorized else f"exit {result.returncode}"
        raise ReadinessError(f"{label}: {category}", fatal=unauthorized)
    return result.stdout


def parse_json(raw: str, label: str) -> dict[str, Any]:
    """Require a JSON object, not an HTML error page or empty response."""
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ReadinessError(f"{label}: invalid JSON") from exc
    if not isinstance(value, dict):
        raise ReadinessError(f"{label}: expected JSON object")
    return value


def verify_states(active: set[str], deadline: float) -> None:
    """Reject stopped/crashed containers and failed one-shot initializers."""
    raw = compose(["ps", "--all", "--format", "json"], "Compose service state", deadline)
    try:
        # Compose versions have emitted both JSON arrays and one JSON row per line.
        records = (
            json.loads(raw) if raw.lstrip().startswith("[") else [json.loads(line) for line in raw.splitlines() if line]
        )
        states = {row["Service"]: row for row in records}
        if len(states) != len(records):
            raise ValueError("ambiguous Compose service records")
    except (ValueError, TypeError, KeyError) as exc:
        raise ReadinessError("Compose service state: invalid response") from exc
    errors = []
    fatal = False
    for service in (*REQUIRED, *(name for name in ("redis", "mcp-context-forge") if name in active), *INITIALIZERS):
        row = states.get(service, {})
        state = row.get("State", "missing")
        if not isinstance(state, str):
            state = "unknown"
        if service in INITIALIZERS and state == "exited" and row.get("ExitCode") == 0:
            continue
        if service not in INITIALIZERS and state == "running":
            continue
        # Only these known status values are safe to print; never print arbitrary
        # Compose response fields or service command lines.
        safe_state = (
            state if state in {"running", "exited", "dead", "created", "restarting", "paused", "missing"} else "unknown"
        )
        exit_code = row.get("ExitCode")
        details = f", exit {exit_code}" if isinstance(exit_code, int) and state == "exited" else ""
        errors.append(f"{service}: {safe_state}{details}")
        fatal = fatal or state in {"exited", "dead", "paused"}
    if errors:
        raise ReadinessError("; ".join(errors), fatal=fatal)


def local_port(service: str, target: int, deadline: float) -> tuple[str, int]:
    """Use the chosen project's actual published port and only a loopback host."""
    output = compose(["port", service, str(target)], f"{service} published port", deadline)
    for line in output.splitlines():
        host, sep, port = line.strip().rpartition(":")
        if sep and port.isdigit() and 0 < int(port) < 65536:
            if host in ("0.0.0.0", "127.0.0.1", "localhost"):
                return ("127.0.0.1", int(port))
            if host in ("[::]", "[::1]", "::", "::1"):
                return ("::1", int(port))
    raise ReadinessError(f"{service}: no loopback-compatible published port")


def post_json(
    service: str,
    target: int,
    path: str,
    data: dict[str, Any],
    auth: str,
    deadline: float,
) -> dict[str, Any]:
    """Probe a read-only REST operation; require successful transport and JSON."""
    host, port = local_port(service, target, deadline)
    conn = http.client.HTTPConnection(host, port, timeout=min(5, remaining(deadline)))
    try:
        conn.request(
            "POST",
            path,
            body=json.dumps(data).encode(),
            headers={"Content-Type": "application/json", "Authorization": auth},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ReadinessError(f"{service}: HTTP {response.status}", fatal=response.status in (401, 403))
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ReadinessError(f"{service}: response too large")
        return parse_json(raw.decode(), service)
    except (OSError, http.client.HTTPException, UnicodeError, ValueError) as exc:
        raise ReadinessError(f"{service}: tracking/API request failed") from exc
    finally:
        conn.close()


def verify_probes(active: set[str], config: dict[str, Any], env: dict[str, str], deadline: float) -> None:
    """Require actual read-only operations, beyond container state/health."""
    sql = compose(["exec", "-T", "postgres", "sh", "-ec", SQL_PROBE], "Postgres authenticated SELECT 1", deadline)
    if sql.strip() != "1":
        raise ReadinessError("Postgres authenticated SELECT 1: unexpected result")

    # The service already completed initialization; this is a fresh signed
    # read-only S3 request, not a reuse of an old successful initializer status.
    compose(
        [
            "run",
            "--rm",
            "-T",
            "--no-deps",
            "--pull",
            "never",
            "--entrypoint",
            "/bin/sh",
            "createbuckets",
            "-ec",
            S3_PROBE,
        ],
        "S3 authenticated list-buckets/head-bucket",
        deadline,
        limit=25,
    )

    # Milvus 2.4 REST list-collections is read-only. HTTP 200 alone is not
    # success: application errors also return HTTP 200 with a nonzero code.
    user = env.get("MILVUS_USER", "root")
    password = env.get("MILVUS_PASSWORD", "milvus")
    milvus = post_json(
        "milvus-standalone",
        19530,
        "/v2/vectordb/collections/list",
        {"dbName": "default"},
        f"Bearer {user}:{password}",
        deadline,
    )
    if type(milvus.get("code")) is not int or milvus["code"] != 0 or not isinstance(milvus.get("data"), list):
        raise ReadinessError("Milvus list collections: API did not return successful collection data")

    # Use the exact credentials resolved by Compose for this MLflow service.
    # A bad account is a failure; never retry with an alternate admin identity.
    mlflow_env = config["services"]["mlflow-server"].get("environment", {})
    username = mlflow_env.get("MLFLOW_TRACKING_USERNAME")
    password = mlflow_env.get("MLFLOW_TRACKING_PASSWORD")
    if not isinstance(username, str) or not username or not isinstance(password, str) or not password:
        raise ReadinessError("MLflow: tracking credentials not configured", fatal=True)
    token = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    mlflow = post_json(
        "mlflow-server",
        5000,
        "/api/2.0/mlflow/experiments/search",
        {"max_results": 1},
        f"Basic {token}",
        deadline,
    )
    if not isinstance(mlflow.get("experiments"), list):
        raise ReadinessError("MLflow search experiments: missing experiment list")

    # Optional MCP profile is only applicable when Compose actually includes it.
    if (
        "redis" in active
        and compose(["exec", "-T", "redis", "redis-cli", "ping"], "Optional Redis PING", deadline).strip() != "PONG"
    ):
        raise ReadinessError("Optional Redis PING: invalid response")
    if "mcp-context-forge" in active:
        compose(
            [
                "exec",
                "-T",
                "mcp-context-forge",
                "sh",
                "-ec",
                'wget --no-verbose --tries=1 --timeout=5 --spider "http://localhost:$PORT/health"',
            ],
            "Optional MCP gateway health",
            deadline,
        )


def run(start: bool, timeout: float) -> int:
    """Start once, then poll actual probes until the bounded deadline."""
    deadline = time.monotonic() + timeout
    try:
        active = set(compose(["config", "--services"], "Compose active service configuration", deadline).split())
        config = parse_json(
            compose(["config", "--format", "json"], "Compose configuration", deadline), "Compose configuration"
        )
        services = config.get("services")
        if (
            not isinstance(services, dict)
            or not {*REQUIRED, *INITIALIZERS}.issubset(active)
            or not active.issubset(services)
        ):
            raise ReadinessError("canonical required services missing from Compose configuration", fatal=True)
        raw_env = compose(["config", "--environment"], "Compose effective environment", deadline)
        env = dict(line.split("=", 1) for line in raw_env.splitlines() if "=" in line)
        if start:
            compose(["up", "-d"], "Compose startup", deadline, limit=timeout)
        last = ""
        while True:
            try:
                verify_states(active, deadline)
                verify_probes(active, config, env, deadline)
                remaining(deadline)
            except ReadinessError as exc:
                if not start or exc.fatal or time.monotonic() >= deadline:
                    raise
                detail = str(exc)
                if detail != last:
                    print(f"Waiting for infrastructure: {detail}", file=sys.stderr)
                    last = detail
                time.sleep(min(2, max(0, deadline - time.monotonic())))
                if time.monotonic() >= deadline:
                    raise ReadinessError(f"deadline exceeded while waiting for {detail}", fatal=True) from exc
            else:
                print(
                    "Infrastructure ready: Postgres SQL, authenticated S3, Milvus and MLflow read-only probes passed."
                    + (" Optional MCP/Redis health passed." if {"redis", "mcp-context-forge"} <= active else "")
                )
                return 0
    except ReadinessError as exc:
        print(
            f"Infrastructure NOT ready: {exc}. Inspect scripts/infra-compose.sh ps --all and service logs.",
            file=sys.stderr,
        )
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--start", action="store_true", help="start the selected local stack once and wait for readiness")
    mode.add_argument("--check", action="store_true", help="check an existing stack without starting services")
    parser.add_argument("--timeout", type=float, help="total deadline in seconds")
    args = parser.parse_args()
    timeout = (
        args.timeout if args.timeout is not None else (DEFAULT_START_TIMEOUT if args.start else DEFAULT_CHECK_TIMEOUT)
    )
    if not 0 < timeout <= 600:
        parser.error("--timeout must be positive and no more than 600 seconds")
    return run(args.start, timeout)


if __name__ == "__main__":
    raise SystemExit(main())
