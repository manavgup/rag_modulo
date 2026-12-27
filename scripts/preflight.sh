#!/usr/bin/env bash
# Quick, non-Docker checks against dependencies already installed from lockfiles.
set -euo pipefail

usage() {
    cat <<'USAGE'
Usage: bash scripts/preflight.sh [--backend | --frontend | --full]

  (no option)  Backend lint, unit tests and frontend tests
  --backend    Backend lock/config, lint, format and unit tests
  --frontend   Frontend tests (including CI coverage evidence)
  --full       Both sides, adding backend coverage and frontend production build

Run before committing/pushing. No dependency installs or Docker startup.
GitHub CI, security scans, live integration and E2E tests remain separate gates.
USAGE
}

mode="${1:-all}"
if [[ $# -gt 1 ]]; then
    usage >&2
    exit 2
fi
case "$mode" in
    all|--backend|--frontend|--full) ;;
    --help|-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
root="$PWD"
started=$SECONDS

run_check() {
    local label="$1" start=$SECONDS status
    shift
    printf '\n==> %s\n' "$label"
    if "$@"; then
        printf 'PASS: %s (%ss)\n' "$label" "$((SECONDS - start))"
    else
        status=$?
        printf 'FAIL: %s (exit %s, %ss)\n' "$label" "$status" "$((SECONDS - start))" >&2
        exit "$status"
    fi
}

run_check "Working tree whitespace/conflict markers" git diff --check HEAD

if [[ "$mode" != "--frontend" ]]; then
    run_check "Poetry lock consistency" poetry check --lock
    run_check "Pre-commit YAML syntax" poetry run python -c 'import pathlib, yaml; yaml.safe_load(pathlib.Path(".pre-commit-config.yaml").read_text())'
    run_check "Backend Ruff lint" poetry run ruff check backend --config pyproject.toml
    run_check "Backend Ruff format" poetry run ruff format --check backend --config pyproject.toml
    pytest_args=(tests/unit/ -q --tb=short --maxfail=5)
    if [[ "$mode" == "--full" ]]; then
        pytest_args+=(--cov=backend/rag_solution --cov-report=term-missing --cov-report=html)
    fi
    run_check "Backend unit tests" env TESTING=true SKIP_AUTH=true DEVELOPMENT_MODE=true poetry run pytest "${pytest_args[@]}"
else
    echo "SKIP: backend checks (frontend-only selection)"
fi

if [[ "$mode" != "--backend" ]]; then
    cd -- "$root/frontend"
    run_check "Frontend unit tests and coverage evidence" env CI=true npm run test:ci
    if [[ "$mode" == "--full" ]]; then
        run_check "Frontend production build" env CI=true npm run build
    else
        echo "SKIP: frontend production build (use --full)"
    fi
else
    echo "SKIP: frontend checks (backend-only selection)"
fi

echo
echo "Local preflight passed in $((SECONDS - started))s. This is not the GitHub CI gate."
echo "Not run: pre-commit hooks, full configuration/security scans, integration and E2E tests."
