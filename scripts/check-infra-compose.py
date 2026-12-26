"""Validate actual Compose storage models without starting containers or exposing config."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "rag-modulo-codespaces"
BASE = "docker-compose-infra.yml"
OVERRIDE = "docker-compose-infra.codespaces.yml"
DEFAULT_VOLUMES = {"postgres_data", "etcd_data", "rustfs_data", "milvus_data"}
ALL_VOLUMES = DEFAULT_VOLUMES | {"redis_data", "mcp_tools"}
DEFAULT_SERVICES = {
    "postgres",
    "rustfs-volume-init",
    "minio",
    "createbuckets",
    "milvus-etcd",
    "milvus-standalone",
    "mlflow-server",
}
ALL_SERVICES = DEFAULT_SERVICES | {"redis", "mcp-context-forge"}


def require(condition: bool, message: str) -> None:
    """Fail without rendering interpolated credentials from Compose config."""
    if not condition:
        raise ValueError(message)


def render(command: list[str], profiles: list[str], cloud: bool) -> dict[str, Any]:
    """Render exactly one model using the project's example environment."""
    args = [*command, "--env-file", ".env.example", *profiles, "-f", BASE]
    if cloud:
        args.extend(["-p", PROJECT, "-f", OVERRIDE])
    env = {key: value for key, value in os.environ.items() if key not in {"COMPOSE_PROFILES", "COMPOSE_PROJECT_NAME"}}
    result = subprocess.run(
        [*args, "config", "--format", "json"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    kind = "Codespaces" if cloud else "local"
    profile = "all profiles" if profiles else "default profile"
    require(result.returncode == 0, f"Cannot render {kind} Compose model ({profile}); exit {result.returncode}")
    try:
        model = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON from {kind} Compose model ({profile})") from error
    require(isinstance(model, dict), f"Invalid {kind} Compose model ({profile})")
    return model


def validate(command: list[str]) -> None:
    """All expected volumes are isolated, and the service definitions remain identical."""
    for profiles, volumes, services in (
        ([], DEFAULT_VOLUMES, DEFAULT_SERVICES),
        (["--profile", "*"], ALL_VOLUMES, ALL_SERVICES),
    ):
        local = render(command, profiles, cloud=False)
        cloud = render(command, profiles, cloud=True)
        profile = "all profiles" if profiles else "default profile"
        require(set(local["volumes"]) == set(cloud["volumes"]) == volumes, f"Unexpected volume set ({profile})")
        require(
            set(local["services"]) == services and local["services"] == cloud["services"],
            f"Unexpected service definitions ({profile})",
        )
        for key in sorted(volumes):
            local_volume = local["volumes"][key]
            cloud_volume = cloud["volumes"][key]
            require(local_volume["driver_opts"]["o"] == "bind", f"Local bind changed for {key} ({profile})")
            require(not cloud_volume.get("driver_opts"), f"Codespaces driver options not cleared for {key} ({profile})")
            require(
                cloud_volume.get("name") == f"{PROJECT}_{key}",
                f"Unexpected Codespaces volume name for {key} ({profile})",
            )
            require(
                cloud_volume.get("driver", "local") == "local" and not cloud_volume.get("external"),
                f"Codespaces volume is not managed locally for {key} ({profile})",
            )
        print(
            f"Verified local bind volumes and separate Codespaces managed volumes ({profile}, {len(volumes)} volumes)"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-binary", help="Optional explicit Compose v2 executable for local tests")
    args = parser.parse_args()
    command = [args.compose_binary] if args.compose_binary else ["docker", "compose"]
    try:
        validate(command)
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, AttributeError):
        print("Infrastructure Compose model validation could not complete", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Infrastructure Compose model validation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
