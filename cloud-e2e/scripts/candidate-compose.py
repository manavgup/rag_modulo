#!/usr/bin/env python3
"""Prepare the trusted cloud test stack for the exact candidate images.

Fail closed if the trusted base Compose shape changes unexpectedly. Do not
load or execute a candidate's Compose file on the cloud deployment runner.
"""
import sys
from pathlib import Path

MODEL_BASE = "    image: rag-modulo-cloud-e2e-backend:local\n"
MODEL_RUNTIME = "    image: rag-modulo-cloud-e2e-models:local\n"
FRONTEND_MOUNT = "    volumes:\n      - ./nginx.conf:/etc/nginx/conf.d/default.conf:ro\n"


def candidate_compose(source: str) -> str:
    if source.count("\n  backend:\n") != 1 or source.count("\n  frontend:\n") != 1:
        raise ValueError("Unexpected trusted backend/frontend service layout")
    prefix, backend = source.split("\n  backend:\n", 1)
    backend, frontend = backend.split("\n  frontend:\n", 1)
    if prefix.count(MODEL_BASE) != 2:
        raise ValueError("Expected exactly two model service images")
    prefix = prefix.replace(MODEL_BASE, MODEL_RUNTIME)
    if backend.count("    build:\n") != 1 or backend.count("    ports:\n") != 1:
        raise ValueError("Expected exactly one backend build and port block")
    if not backend.startswith("    # Published dependencies") or MODEL_BASE not in backend:
        raise ValueError("Unexpected trusted backend overlay layout")
    _, rest = backend.split("    ports:\n", 1)
    backend = "    image: ${BACKEND_IMAGE:?}\n    pull_policy: never\n    ports:\n" + rest
    if frontend.count(FRONTEND_MOUNT) != 1:
        raise ValueError("Expected exactly one frontend configuration mount")
    frontend = frontend.replace(FRONTEND_MOUNT, "", 1)
    if not frontend.startswith("    image: ${FRONTEND_IMAGE:?}\n"):
        raise ValueError("Unexpected trusted frontend image layout")
    return prefix + "\n  backend:\n" + backend + "\n  frontend:\n" + frontend


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: candidate-compose.py SOURCE DESTINATION")
    Path(sys.argv[2]).write_text(candidate_compose(Path(sys.argv[1]).read_text()))
