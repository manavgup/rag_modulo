#!/usr/bin/env bash
# Capture structured before/after cloud resource lifecycle evidence for the HTML locker.
# Usage:
#   capture-lifecycle.sh before <aws|azure>
#   capture-lifecycle.sh after  <aws|azure>
set -euo pipefail

PHASE="${1:-}"
PROVIDER="${2:-${CLOUD_PROVIDER:-}}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DIAGRAM_JS="${SCRIPT_DIR}/lifecycle-diagram.js"

if [[ -z "${PHASE}" || -z "${PROVIDER}" ]]; then
  echo "Usage: $0 before|after <aws|azure>" >&2
  exit 2
fi
if [[ "${PROVIDER}" != "aws" && "${PROVIDER}" != "azure" ]]; then
  echo "Provider must be aws or azure (got: ${PROVIDER})" >&2
  exit 2
fi

EVIDENCE_DIR="${EVIDENCE_DIR:-${REPO_ROOT}/evidence/${PROVIDER}}"
mkdir -p "${EVIDENCE_DIR}"

RUN_ID="${RUN_ID:-unknown}"
REGION="${REGION:-}"
if [[ -z "${REGION}" ]]; then
  if [[ "${PROVIDER}" == "aws" ]]; then
    REGION="${AWS_REGION:-ca-central-1}"
  else
    REGION="${AZURE_LOCATION:-canadacentral}"
  fi
fi

TF_DIR="${TF_DIR:-${REPO_ROOT}/cloud-e2e/terraform/${PROVIDER}}"
TFSTATE_KEY="${TFSTATE_KEY:-e2e/${RUN_ID}/terraform.tfstate}"

capture_before() {
  local show_json="${EVIDENCE_DIR}/terraform-show.json"
  local out="${EVIDENCE_DIR}/lifecycle-before.json"

  if [[ ! -d "${TF_DIR}" ]]; then
    echo "Terraform directory missing: ${TF_DIR}" >&2
    exit 1
  fi

  echo "Capturing provisioned inventory via terraform show -json (${PROVIDER})..."
  (
    cd "${TF_DIR}"
    terraform show -json > "${show_json}"
  )

  local args=(
    inventory
    --provider "${PROVIDER}"
    --region "${REGION}"
    --run-id "${RUN_ID}"
    --input "${show_json}"
    --output "${out}"
    --tfstate-key "${TFSTATE_KEY}"
  )

  if [[ "${PROVIDER}" == "aws" ]]; then
    local bucket="${AWS_TFSTATE_BUCKET:-}"
    args+=(--tfstate-backend s3)
    if [[ -n "${bucket}" ]]; then
      args+=(--tfstate-bucket "${bucket}" --tfstate-location "s3://${bucket}/${TFSTATE_KEY}")
    fi
  else
    local account="${AZURE_TFSTATE_STORAGE_ACCOUNT:-${TFSTATE_STORAGE_ACCOUNT:-}}"
    local rg="${AZURE_RESOURCE_GROUP:-}"
    args+=(--tfstate-backend azurerm --tfstate-container tfstate)
    if [[ -n "${account}" ]]; then
      args+=(--tfstate-storage-account "${account}" --tfstate-location "${account}/tfstate/${TFSTATE_KEY}")
    fi
    if [[ -n "${rg}" ]]; then
      args+=(--tfstate-resource-group "${rg}")
    fi
  fi

  node "${DIAGRAM_JS}" "${args[@]}"
  echo "Before-teardown inventory written to ${out}"
}

capture_after() {
  local teardown="${EVIDENCE_DIR}/teardown.json"
  local out="${EVIDENCE_DIR}/lifecycle-after.json"
  local destroy_outcome="${DESTROY_OUTCOME:-unknown}"
  local teardown_verified="${TEARDOWN_VERIFIED:-}"
  local tfstate_deleted="${TFSTATE_DELETED:-false}"
  local shared_backend="${TFSTATE_SHARED_BACKEND:-}"

  if [[ -z "${shared_backend}" ]]; then
    if [[ "${PROVIDER}" == "aws" ]]; then
      shared_backend="s3://${AWS_TFSTATE_BUCKET:-<shared-tfstate-bucket>}"
    else
      shared_backend="azurerm://${AZURE_TFSTATE_STORAGE_ACCOUNT:-${TFSTATE_STORAGE_ACCOUNT:-<shared-storage-account>}}/tfstate"
    fi
  fi

  echo "Capturing post-teardown lifecycle (${PROVIDER})..."
  node "${DIAGRAM_JS}" after \
    --provider "${PROVIDER}" \
    --region "${REGION}" \
    --run-id "${RUN_ID}" \
    --teardown "${teardown}" \
    --output "${out}" \
    --destroy-outcome "${destroy_outcome}" \
    --teardown-verified "${teardown_verified}" \
    --tfstate-deleted "${tfstate_deleted}" \
    --tfstate-key "${TFSTATE_KEY}" \
    --tfstate-shared-backend "${shared_backend}"

  echo "Post-teardown lifecycle written to ${out}"
}

case "${PHASE}" in
  before) capture_before ;;
  after) capture_after ;;
  *)
    echo "Phase must be before or after (got: ${PHASE})" >&2
    exit 2
    ;;
esac
