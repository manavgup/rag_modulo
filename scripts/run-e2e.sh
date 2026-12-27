#!/usr/bin/env bash
# Real HTTP only. Never start or tear down the user's development Compose project.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
root="$PWD"

suite=tests/e2e_http
config=pytest-e2e-http.ini
extra=()
case "${1:-}" in
    "") ;;
    --parallel) extra=(-n 2) ;;
    --smoke) suite=tests/smoke; config=tests/smoke/pytest.ini ;;
    *) echo "Usage: bash scripts/run-e2e.sh [--parallel | --smoke]" >&2; exit 2 ;;
esac
if (( $# > 1 )); then
    echo "Only one E2E mode can be selected" >&2
    exit 2
fi
[[ -d "$suite" ]] || { echo "Missing required real HTTP suite: $suite" >&2; exit 1; }
if [[ "${1:-}" == "--smoke" && ! -f "$suite/seed_provider.py" ]]; then
    echo "Missing required isolated smoke seed: $suite/seed_provider.py" >&2
    exit 1
fi
if [[ "${E2E_UI_EVIDENCE:-0}" == "1" ]]; then
    [[ "${1:-}" == "--smoke" && -n "${E2E_ARTIFACT_DIR:-}" ]] || {
        echo "Isolated UI proof requires --smoke and an artifact directory" >&2
        exit 2
    }
    command -v node >/dev/null || { echo "Install locked frontend build tools first" >&2; exit 1; }
fi
command -v poetry >/dev/null || { echo "Install the locked Poetry dev/test environment first" >&2; exit 1; }
docker compose version >/dev/null

# A random private scratch directory produces a unique Compose project name;
# its name is not caller-overridable. Explicit -f/-p/--env-file ensure we do
# not pick up the project's development compose files or .env.
tmp="$(mktemp -d "${TMPDIR:-/tmp}/rag-e2e-XXXXXXXXXXXX")"
project="$(basename "$tmp" | tr '[:upper:]' '[:lower:]')"
export ATLAS_BACKEND_PROOF_IMAGE="${project}-backend-e2e:latest"
compose=(docker compose --project-name "$project" --env-file /dev/null -f "$root/docker-compose-e2e.yml")
started=false
artifact_dir="${E2E_ARTIFACT_DIR:-}"
if [[ -n "$artifact_dir" ]]; then
    [[ -d "$artifact_dir" && ! -e "$artifact_dir/e2e-junit.xml" ]] || {
        echo "E2E_ARTIFACT_DIR must exist and have no prior e2e-junit.xml" >&2
        rm -rf -- "$tmp"
        exit 1
    }
fi

check_empty_project() {
    # A successful down is not enough if resources remain. Query the same
    # unique project label; never enumerate or delete unrelated resources.
    local leftovers
    leftovers=$(docker ps -aq --filter "label=com.docker.compose.project=$project") || return $?
    [[ -z "$leftovers" ]] || return 1
    leftovers=$(docker volume ls -q --filter "label=com.docker.compose.project=$project") || return $?
    [[ -z "$leftovers" ]] || return 1
    leftovers=$(docker network ls -q --filter "label=com.docker.compose.project=$project") || return $?
    [[ -z "$leftovers" ]] || return 1
}
capture_evidence() {
    [[ -n "$artifact_dir" ]] || return 0
    "${compose[@]}" ps --all > "$artifact_dir/compose-status.txt" 2>&1 || return $?
    "${compose[@]}" logs --no-color > "$artifact_dir/compose-logs.txt" 2>&1 || return $?
}
tear_down() {
    "${compose[@]}" down --volumes --remove-orphans --rmi local || return $?
    check_empty_project || return $?
    echo "Verified no containers, volumes or networks remain for $project"
}
cleanup() {
    status=$?
    trap - EXIT INT TERM
    if [[ "$started" == true ]]; then
        if ! capture_evidence; then
            echo "ERROR: failed to capture isolated Compose evidence" >&2
            [[ "$status" != 0 ]] || status=1
        fi
        if tear_down; then
            echo "Removed isolated E2E project: $project"
        else
            echo "ERROR: cleanup failed for isolated project $project" >&2
            [[ "$status" != 0 ]] || status=1
        fi
    fi
    if [[ -n "$artifact_dir" && -f "$tmp/e2e-junit.xml" ]]; then
        if [[ -e "$artifact_dir/e2e-junit.xml" ]] || ! cp -- "$tmp/e2e-junit.xml" "$artifact_dir/e2e-junit.xml"; then
            echo "ERROR: failed to preserve fresh E2E JUnit evidence" >&2
            [[ "$status" != 0 ]] || status=1
        fi
    fi
    rm -rf -- "$tmp"
    if [[ "$status" == 0 ]]; then
        echo "E2E tests passed and isolated project removed: $project"
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"${compose[@]}" config --quiet
check_empty_project || { echo "Refusing to reuse nonempty E2E project $project" >&2; exit 1; }
echo "Starting isolated E2E project: $project"
started=true
"${compose[@]}" build backend-e2e
"${compose[@]}" build generation-server
# Use locked runtime PyMuPDF without modifying host or canonical image dependencies.
docker run --rm --network none --label "com.docker.compose.project=$project" \
    --user "$(id -u):$(id -g)" \
    -v "$ATLAS_DOCLING_ASSETS/annual:/annual" \
    -v "$root/frontend/e2e/smoke/verify-full-annual-reports.py:/proof/verify-full-annual-reports.py:ro" \
    -v "$root/frontend/e2e/smoke/annual-report-provenance.json:/proof/annual-report-provenance.json:ro" \
    "$ATLAS_BACKEND_PROOF_IMAGE" python /proof/verify-full-annual-reports.py |& tee "$artifact_dir/annual-provenance.log"
cp "$ATLAS_DOCLING_ASSETS/annual/annual-proof-manifest.json" "$artifact_dir/annual-proof-manifest.json"
"${compose[@]}" up -d --wait --wait-timeout 300
address=$("${compose[@]}" port backend-e2e 8000)
if [[ ! "$address" =~ ^127\.0\.0\.1:[1-9][0-9]{0,4}$ ]]; then
    echo "ERROR: expected a dynamically allocated loopback endpoint, got: $address" >&2
    exit 1
fi

export E2E_BASE_URL="http://$address"
export SMOKE_AUTH_MODE=mock
echo "Testing actual HTTP at $E2E_BASE_URL using $suite"
if [[ "${1:-}" == "--smoke" ]]; then
    "${compose[@]}" exec -T -e RAG_SMOKE_FIXTURE=1 backend-e2e python - < "$suite/seed_provider.py"
fi
# Explicit config and --noconftest keep the legacy root fixtures/.env.dev
# away from this remote-process suite. No in-process TestClient fallback.
poetry run pytest -c "$config" --noconftest "$suite" "${extra[@]}" --junitxml="$tmp/e2e-junit.xml"
poetry run python - "$tmp/e2e-junit.xml" <<'PY'
import sys
from xml.etree import ElementTree

cases = list(ElementTree.parse(sys.argv[1]).getroot().iter("testcase"))
if not cases or any(case.find(tag) is not None for case in cases for tag in ("failure", "error", "skipped")):
    raise SystemExit("E2E requires nonempty passing JUnit evidence with no skips, errors, or failures")
print(f"Verified actual HTTP evidence: {len(cases)} passed")
PY
# Optional browser proof runs while the same verified backend is still alive.
if [[ "${E2E_UI_EVIDENCE:-0}" == "1" ]]; then
    browser_status=0
    node frontend/e2e/smoke/isolated-ui-evidence.cjs || browser_status=$?
    if [[ -f "$artifact_dir/annual-functional-results.json" ]]; then
        annual_status=0
        annual_id=$(poetry run python -c 'import json,sys; from uuid import UUID; print(UUID(json.load(open(sys.argv[1]))["collection"]["id"]))' "$artifact_dir/annual-functional-results.json")
        annual_manifest=$(base64 -w0 "$artifact_dir/annual-proof-manifest.json")
        annual_counts=$(poetry run python -c 'import json,sys; print(json.dumps({row["document_id"]:row["chunk_count"] for row in (json.load(open(sys.argv[1])).get("uiStoredChunks") or [])}))' "$artifact_dir/annual-functional-results.json")
        annual_query=""
        if [[ -f "$artifact_dir/annual-query-rbc-fy2025.txt" ]]; then
            annual_query=$(base64 -w0 "$artifact_dir/annual-query-rbc-fy2025.txt")
        fi
        "${compose[@]}" exec -T -e ANNUAL_PROOF_COLLECTION_ID="$annual_id" -e ANNUAL_PROOF_MANIFEST="$annual_manifest" -e ANNUAL_QUERY_RESULT="$annual_query" -e ANNUAL_UI_COUNTS="$annual_counts" backend-e2e python - < frontend/e2e/smoke/inspect-annual-report-chunks.py |& tee "$artifact_dir/annual-stored-chunks.log" || annual_status=$?
        if [[ "$browser_status" == 0 && "$annual_status" != 0 ]]; then browser_status=$annual_status; fi
    fi
    if [[ "$browser_status" != 0 ]]; then exit "$browser_status"; fi
fi
# Show success only after evidence and teardown succeeded.
capture_evidence
tear_down
started=false
