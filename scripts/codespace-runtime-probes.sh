#!/usr/bin/env bash
# Run only in a dedicated test Codespace already prepared by the maintainer.
set -euo pipefail

expected_sha="$1"
cd /workspaces/rag_modulo
[[ "$(git rev-parse HEAD)" == "$expected_sha" ]] || {
  echo "Codespace checkout differs from workflow SHA" >&2
  exit 1
}
[[ -z "$(git status --porcelain)" ]] || {
  echo "Codespace checkout is not clean" >&2
  exit 1
}
printf 'Verified remote checkout %s\n' "$expected_sha"

poetry check --lock
response=$(curl --silent --show-error --max-time 30 --write-out '\n%{http_code}' http://localhost:8000/api/health)
http_status=${response##*$'\n'}
health=${response%$'\n'*}
printf 'Backend health HTTP status: %s\n' "$http_status"
[[ "$http_status" == 200 ]]
# The endpoint may legitimately skip a nonconfigured external LLM provider;
# that is not verification of that provider. Require the local app dependencies.
jq -e '.status == "healthy" and .components.vectordb.status == "healthy"
       and .components.datastore.status == "healthy"
       and .components.file_system.status == "healthy"' >/dev/null <<<"$health"
jq -r '.components | to_entries[] | "Component \(.key): \(.value.status)"' <<<"$health"
page=$(curl --fail --silent --show-error --max-time 30 http://localhost:3000/)
grep -Fq 'id="root"' <<<"$page"
grep -Fq '<title>RAG Modulo Agentic Platform</title>' <<<"$page"
echo "Frontend HTTP returned application HTML"
PYTHONPATH=backend poetry run python -m rag_solution.cli.main --help >/dev/null
echo "CLI help ran successfully"
printf 'CODESPACE_RUNTIME_SMOKE_OK=%s\n' "$expected_sha"
