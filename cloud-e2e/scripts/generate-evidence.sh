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
    RESOURCE_INFO=$(jq -nc --arg id "${INSTANCE_ID:-}" --arg ip "${PUBLIC_IP:-}" --arg size "${VM_SIZE:-}" \
        '{instance_id: $id, public_ip: $ip, region: "ca-central-1", instance_type: $size, disk_size_gb: 80}')
elif [ "${CLOUD_PROVIDER}" = "azure" ]; then
    RESOURCE_INFO=$(jq -nc --arg id "${VM_ID:-}" --arg ip "${PUBLIC_IP:-}" --arg size "${VM_SIZE:-}" \
        '{vm_id: $id, public_ip: $ip, location: "canadacentral", vm_size: $size, disk_size_gb: 80}')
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

REPO_URL="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-manavgup/rag_modulo}"
WORKFLOW_RUN_ID="${GITHUB_RUN_ID:-${RUN_ID}}"
WORKFLOW_ATTEMPT="${GITHUB_RUN_ATTEMPT:-1}"

# Estimated spend from the time the VM was provisioned until teardown finished.
NOW_EPOCH="$(date +%s)"
PROVISIONED_AT="${PROVISIONED_AT:-${NOW_EPOCH}}"
HOURLY_USD="${HOURLY_USD:-0}"
BUDGET_USD="${BUDGET_USD:-5}"
COST=$(jq -n --argjson start "${PROVISIONED_AT}" --argjson end "${NOW_EPOCH}" \
    --argjson hourly "${HOURLY_USD}" --argjson budget "${BUDGET_USD}" \
    '(($end - $start) / 3600) as $hours
     | {hourly_usd: $hourly, hours: (($hours * 100 | round) / 100),
        estimated_usd: (($hours * $hourly * 100 | round) / 100), budget_usd: $budget}
     | . + {within_budget: ($hourly > 0 and .estimated_usd <= $budget)}')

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
    --argjson screenshots "$(( $(count_files "${EVIDENCE_DIR}/screenshots" '*.jpg') + $(count_files "${EVIDENCE_DIR}/screenshots" '*.png') ))" \
    --argjson searches "$(count_files "${EVIDENCE_DIR}/searches" '*.json')" \
    --slurpfile acceptance "${EVIDENCE_DIR}/.acceptance.tmp" \
    --slurpfile checks "${EVIDENCE_DIR}/.teardown.tmp" \
    --arg repo_url "${REPO_URL}" \
    --arg workflow_run_id "${WORKFLOW_RUN_ID}" \
    --arg workflow_attempt "${WORKFLOW_ATTEMPT}" \
    --arg workflow "${GITHUB_WORKFLOW:-Cloud E2E Acceptance}" \
    --arg job "${GITHUB_JOB:-${CLOUD_PROVIDER}-e2e}" \
    --arg ref "${GITHUB_REF:-}" \
    --argjson cost "${COST}" \
    '{
      metadata: {
        run_id: $run_id, github_sha: $github_sha, cloud_provider: $cloud_provider, generated_at: $generated_at,
        workflow: $workflow, job: $job, ref: $ref,
        workflow_run_id: $workflow_run_id, workflow_run_attempt: $workflow_attempt,
        workflow_run_url: "\($repo_url)/actions/runs/\($workflow_run_id)/attempts/\($workflow_attempt)",
        commit_url: "\($repo_url)/commit/\($github_sha)"
      },
      provisioning: {status: $provision, resources: $resources},
      cost: $cost,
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
jq '{metadata, provisioning, cost, acceptance, teardown}' "${EVIDENCE_DIR}/evidence.json"
