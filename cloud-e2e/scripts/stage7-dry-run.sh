#!/usr/bin/env bash
# Local dry-run of the stage 7 harness against a canned SourceItem fixture (no paid cloud).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
EVIDENCE_DIR="${EVIDENCE_DIR:-/tmp/stage7-dry-run}"
mkdir -p "${EVIDENCE_DIR}/screenshots" "${EVIDENCE_DIR}/searches"
export DRY_RUN=1 EVIDENCE_DIR RUN_ID="${RUN_ID:-dry}" CLOUD_PROVIDER=aws
export MANIFEST_FILE="${ROOT}/cloud-e2e/annual-reports.json"
export RESULTS_FILE="${EVIDENCE_DIR}/acceptance-results.json"
node "${ROOT}/cloud-e2e/scripts/stage7-one-collection.mjs"
jq -e '.overall_status == "PASSED" and (.checks | length) >= 2 and any(.checks[]; .id == "dry-run-followup-rewrite" and .passed)' \
  "${RESULTS_FILE}" > /dev/null
echo "Dry-run evidence: ${EVIDENCE_DIR}/acceptance-results.json"
