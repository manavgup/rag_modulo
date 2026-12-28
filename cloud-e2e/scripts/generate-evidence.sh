#!/usr/bin/env bash
set -euo pipefail

# Generate evidence JSON for a cloud provider, merging acceptance-results if present.
CLOUD_PROVIDER="${1:-${CLOUD_PROVIDER:-unknown}}"
RUN_ID="${RUN_ID:-unknown}"
GITHUB_SHA="${GITHUB_SHA:-unknown}"
ACCEPTANCE_STATUS="${ACCEPTANCE_STATUS:-unknown}"
TEARDOWN_VERIFIED="${TEARDOWN_VERIFIED:-}"
EVIDENCE_DIR="evidence/${CLOUD_PROVIDER}"

mkdir -p "${EVIDENCE_DIR}"

if [ "${CLOUD_PROVIDER}" = "aws" ]; then
    INSTANCE_ID="${INSTANCE_ID:-unknown}"
    PUBLIC_IP="${PUBLIC_IP:-unknown}"
    RESOURCE_INFO=$(jq -nc \
        --arg id "${INSTANCE_ID}" \
        --arg ip "${PUBLIC_IP}" \
        '{instance_id: $id, public_ip: $ip, region: "ca-central-1"}')
elif [ "${CLOUD_PROVIDER}" = "azure" ]; then
    VM_ID="${VM_ID:-unknown}"
    PUBLIC_IP="${PUBLIC_IP:-unknown}"
    RESOURCE_INFO=$(jq -nc \
        --arg id "${VM_ID}" \
        --arg ip "${PUBLIC_IP}" \
        '{vm_id: $id, public_ip: $ip, location: "canadacentral"}')
else
    RESOURCE_INFO='{}'
fi

if [ "${TEARDOWN_VERIFIED}" = "true" ]; then
    TEARDOWN_STATUS="verified_clean"
elif [ "${TEARDOWN_VERIFIED}" = "false" ]; then
    TEARDOWN_STATUS="residual_resources_found"
else
    TEARDOWN_STATUS="pending_verification"
fi

ACCEPTANCE_FILE=""
if [ -f "${EVIDENCE_DIR}/acceptance-results.json" ]; then
    ACCEPTANCE_FILE="${EVIDENCE_DIR}/acceptance-results.json"
elif [ -f "${EVIDENCE_DIR}/acceptance-result.json" ]; then
    ACCEPTANCE_FILE="${EVIDENCE_DIR}/acceptance-result.json"
fi

SCREENSHOT_COUNT=0
if [ -d "${EVIDENCE_DIR}/screenshots" ]; then
    SCREENSHOT_COUNT=$(find "${EVIDENCE_DIR}/screenshots" -type f \( -name '*.png' -o -name '*.jpg' \) | wc -l | tr -d ' ')
fi

SEARCH_COUNT=0
if [ -d "${EVIDENCE_DIR}/searches" ]; then
    SEARCH_COUNT=$(find "${EVIDENCE_DIR}/searches" -type f -name '*.json' | wc -l | tr -d ' ')
fi

ACCEPTANCE_OVERALL="${ACCEPTANCE_STATUS}"
if [ -n "${ACCEPTANCE_FILE}" ]; then
    ACCEPTANCE_OVERALL=$(jq -r '.overall_status // .status // "unknown"' "${ACCEPTANCE_FILE}")
fi

jq -nc \
    --arg run_id "${RUN_ID}" \
    --arg github_sha "${GITHUB_SHA}" \
    --arg cloud_provider "${CLOUD_PROVIDER}" \
    --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --argjson resources "${RESOURCE_INFO}" \
    --arg acceptance_step "${ACCEPTANCE_STATUS}" \
    --arg acceptance_overall "${ACCEPTANCE_OVERALL}" \
    --arg teardown "${TEARDOWN_STATUS}" \
    --argjson screenshots "${SCREENSHOT_COUNT}" \
    --argjson searches "${SEARCH_COUNT}" \
    '{
      metadata: {
        run_id: $run_id,
        github_sha: $github_sha,
        cloud_provider: $cloud_provider,
        generated_at: $generated_at
      },
      provisioning: {
        status: "completed",
        resources: $resources
      },
      acceptance: {
        step_outcome: $acceptance_step,
        overall_status: $acceptance_overall,
        screenshots_captured: $screenshots,
        search_results_captured: $searches,
        tests_run: true
      },
      teardown: {
        status: $teardown
      }
    }' > "${EVIDENCE_DIR}/evidence.json"

# Merge detailed acceptance results into evidence when available
if [ -n "${ACCEPTANCE_FILE}" ]; then
    jq -s '.[0] * {acceptance_details: .[1]}' \
        "${EVIDENCE_DIR}/evidence.json" \
        "${ACCEPTANCE_FILE}" > "${EVIDENCE_DIR}/evidence.json.tmp"
    mv "${EVIDENCE_DIR}/evidence.json.tmp" "${EVIDENCE_DIR}/evidence.json"
fi

echo "Evidence JSON generated at ${EVIDENCE_DIR}/evidence.json"
cat "${EVIDENCE_DIR}/evidence.json"
