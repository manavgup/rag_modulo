#!/usr/bin/env bash
# Run only in a dedicated test Codespace already prepared by the maintainer.
set -euo pipefail

fail() {
  printf 'Codespace runtime probe failed: %s\n' "$1" >&2
  exit 1
}

command -v jq >/dev/null 2>&1 || fail "jq is required in the test Codespace"
expected_sha="$1"
cd /workspaces/rag_modulo || fail "expected Codespace workspace is unavailable"
[[ "$(git rev-parse HEAD)" == "$expected_sha" ]] || fail "Codespace checkout differs from workflow SHA"
[[ -z "$(git status --porcelain)" ]] || fail "Codespace checkout is not clean"
printf 'Verified remote checkout %s\n' "$expected_sha"

poetry check --lock || fail "Poetry lock check failed"
response=$(curl --silent --show-error --max-time 30 --write-out '\n%{http_code}' http://localhost:8000/api/health) \
  || fail "Backend health request failed"
http_status=${response##*$'\n'}
health=${response%$'\n'*}
[[ "$http_status" =~ ^[0-9]{3}$ ]] || fail "Backend health returned an invalid HTTP status"
printf 'Backend health HTTP status: %s\n' "$http_status"
[[ "$http_status" == 200 ]] || fail "Backend health HTTP $http_status; response details omitted"

# Only report known component names and allowlisted statuses. Never emit raw
# health response bodies or arbitrary status/message text (which may include
# service credentials or internal exception details).
summary=$(jq -er '
  .components | objects | . as $components |
  ["vectordb", "datastore", "file_system", "watsonx"][] as $name |
  ($components[$name].status // "missing") as $status |
  "Component \($name): \(if (["healthy","unhealthy","unknown","skipped","missing"] | index($status)) != null then $status else "unrecognized" end)"
' 2>/dev/null <<<"$health") || fail "Backend health response lacks valid component JSON"
printf '%s\n' "$summary"

# The endpoint may legitimately skip a nonconfigured external LLM provider;
# that is not verification of that provider. Require the local app dependencies.
jq -e '.status == "healthy" and .components.vectordb.status == "healthy"
       and .components.datastore.status == "healthy"
       and .components.file_system.status == "healthy"' >/dev/null 2>&1 <<<"$health" \
  || fail "Backend required component health check failed"
page=$(curl --fail --silent --show-error --max-time 30 http://localhost:3000/) \
  || fail "Frontend HTTP request failed"
grep -Fq 'id="root"' <<<"$page" || fail "Frontend HTML missing application root"
grep -Fq '<title>RAG Modulo Agentic Platform</title>' <<<"$page" || fail "Frontend HTML missing application title"
echo "Frontend HTTP returned application HTML"
PYTHONPATH=backend poetry run python -m rag_solution.cli.main --help >/dev/null 2>&1 || fail "CLI help failed"
echo "CLI help ran successfully"
printf 'CODESPACE_RUNTIME_SMOKE_OK=%s\n' "$expected_sha"
