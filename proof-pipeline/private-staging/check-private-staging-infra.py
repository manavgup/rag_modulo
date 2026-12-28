#!/usr/bin/env python3
"""Read-only wrapper for the exact canonical functional readiness probes.

Use only against the explicitly named fresh private staging Compose project.
This wrapper changes the Compose selector, not the readiness assertions.
"""
from __future__ import annotations
import argparse
import importlib.util
import os
from pathlib import Path
import re


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--overlay', type=Path, required=True)
    parser.add_argument('--env-file', type=Path, required=True)
    parser.add_argument('--project', required=True)
    parser.add_argument('--timeout', type=float, default=30)
    args = parser.parse_args()
    if not re.fullmatch(r'rag-staging-[a-z0-9][a-z0-9-]{4,22}[a-z0-9]', args.project):
        parser.error('expected a recorded unique rag-staging-<run-id> project')
    if not 0 < args.timeout <= 600:
        parser.error('timeout must be positive and no greater than 600 seconds')
    repo = args.repo.resolve(strict=True)
    overlay = args.overlay.resolve(strict=True)
    env_file = args.env_file.resolve(strict=True)
    canonical = repo / 'docker-compose-infra.yml'
    managed = repo / 'docker-compose-infra.codespaces.yml'
    script = repo / 'scripts/check-dev-infra.py'
    if not all(path.is_file() for path in (canonical, managed, overlay, env_file, script)):
        parser.error('canonical Compose files, private overlay, private env and probe script are required')
    os.environ['RAG_STAGING_ENV'] = str(env_file)
    os.environ['COMPOSE_PROFILES'] = ''
    spec = importlib.util.spec_from_file_location('canonical_infra_probe', script)
    assert spec is not None and spec.loader is not None
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    probe.COMPOSE = [
        'docker', 'compose', '--env-file', str(env_file), '-p', args.project,
        '-f', str(canonical), '-f', str(managed), '-f', str(overlay),
    ]
    # Pass False explicitly: no startup, stop, repair, volume or record mutation.
    return probe.run(False, args.timeout)


if __name__ == '__main__':
    raise SystemExit(main())
