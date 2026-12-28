#!/usr/bin/env bash
set -euo pipefail

# Generate evidence JSON for a cloud provider, merging acceptance and teardown results.
CLOUD_PROVIDER="${1:-${CLOUD_PROVIDER:-unknown}}"
RUN_ID="${RUN_ID:-unknown}"
GITHUB_SHA="${GITHUB_SHA:-unknown}"
ACCEPTANCE_STATUS="${ACCEPTANCE_STATUS:-unknown}"
TEARDOWN_VERIFIED="${TEARDOWN_VERIFIED:-}"
DESTROY_OUTCOME="${DESTROY_OUTCOME:-unknown}"
PROVISION_OUTCOME="${PROVISION_OUTCOME:-unknown}"
EVIDENCE_DIR="evidence/${CLOUD_PROVIDER}"

mkdir -p "${EVIDENCE_DIR}"

if [ "${CLOUD_PROVIDER}" = "aws" ]; then
    RESOURCE_INFO=$(jq -nc --arg id "${INSTANCE_ID:-}" --arg ip "${PUBLIC_IP:-}" \
        '{instance_id: $id, public_ip: $ip, region: "ca-central-1", instance_type: "m6a.2xlarge", disk_size_gb: 80}')
elif [ "${CLOUD_PROVIDER}" = "azure" ]; then
    RESOURCE_INFO=$(jq -nc --arg id "${VM_ID:-}" --arg ip "${PUBLIC_IP:-}" \
        '{vm_id: $id, public_ip: $ip, location: "canadacentral", vm_size: "Standard_B4ms", disk_size_gb: 80}')
else
    RESOURCE_INFO='{}'
fi

if [ "${TEARDOWN_VERIFIED}" = "true" ] && [ "${DESTROY_OUTCOME}" = "success" ]; then
    TEARDOWN_STATUS="verified_clean"
elif [ "${TEARDOWN_VERIFIED}" = "false" ]; then
    TEARDOWN_STATUS="residual_resources_found"
else
    TEARDOWN_STATUS="failed"
fi

read_json() {
    if [ -s "$1" ] && jq -e . "$1" > /dev/null 2>&1; then cat "$1"; else echo 'null'; fi
}

count_files() {
    if [ -d "$1" ]; then find "$1" -type f -name "$2" | wc -l | tr -d ' '; else echo 0; fi
}

read_json "${EVIDENCE_DIR}/acceptance-results.json" > "${EVIDENCE_DIR}/.acceptance.tmp"
read_json "${EVIDENCE_DIR}/teardown.json" > "${EVIDENCE_DIR}/.teardown.tmp"

jq -n \
    --arg run_id "${RUN_ID}" \
    --arg github_sha "${GITHUB_SHA}" \
    --arg cloud_provider "${CLOUD_PROVIDER}" \
    --arg generated_at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    --arg provision "${PROVISION_OUTCOME}" \
    --argjson resources "${RESOURCE_INFO}" \
    --arg acceptance_step "${ACCEPTANCE_STATUS}" \
    --arg teardown "${TEARDOWN_STATUS}" \
    --arg destroy "${DESTROY_OUTCOME}" \
    --argjson screenshots "$(count_files "${EVIDENCE_DIR}/screenshots" '*.jpg')" \
    --argjson searches "$(count_files "${EVIDENCE_DIR}/searches" '*.json')" \
    --slurpfile acceptance "${EVIDENCE_DIR}/.acceptance.tmp" \
    --slurpfile checks "${EVIDENCE_DIR}/.teardown.tmp" \
    '{
      metadata: {run_id: $run_id, github_sha: $github_sha, cloud_provider: $cloud_provider, generated_at: $generated_at},
      provisioning: {status: $provision, resources: $resources},
      acceptance: {
        step_outcome: $acceptance_step,
        overall_status: (if $acceptance_step == "success" and $acceptance[0].overall_status == "PASSED" then "PASSED" else "FAILED" end),
        screenshots_captured: $screenshots,
        search_results_captured: $searches
      },
      teardown: ({status: $teardown, destroy_outcome: $destroy} + ($checks[0] // {})),
      acceptance_details: $acceptance[0]
    }' > "${EVIDENCE_DIR}/evidence.json"

rm -f "${EVIDENCE_DIR}/.acceptance.tmp" "${EVIDENCE_DIR}/.teardown.tmp"
echo "Evidence JSON generated at ${EVIDENCE_DIR}/evidence.json"
jq '{provisioning, acceptance, teardown}' "${EVIDENCE_DIR}/evidence.json"
