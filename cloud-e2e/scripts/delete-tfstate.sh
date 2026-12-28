#!/usr/bin/env bash
# Delete the per-run Terraform state object/blob after verified-clean teardown.
#
# Call only when BOTH are true:
#   1) terraform destroy succeeded
#   2) residual-resource verification found nothing
#
# Keeps the shared backend bucket / storage account intact.
# Never deletes state when teardown failed or resources remain.
#
# Usage: delete-tfstate.sh <aws|azure>
# Env:
#   RUN_ID (required)
#   AWS: AWS_TFSTATE_BUCKET (required)
#   Azure: AZURE_STORAGE_ACCOUNT (required)
#          AZURE_TFSTATE_CONTAINER (optional, default: tfstate)
#          AZURE_STORAGE_KEY (optional; falls back to --auth-mode login)

set -euo pipefail

PROVIDER="${1:-}"
if [ -z "${PROVIDER}" ]; then
    echo "Usage: $0 <aws|azure>" >&2
    exit 2
fi

RUN_ID="${RUN_ID:?RUN_ID is required}"
STATE_KEY="e2e/${RUN_ID}/terraform.tfstate"

case "${PROVIDER}" in
    aws)
        BUCKET="${AWS_TFSTATE_BUCKET:?AWS_TFSTATE_BUCKET is required}"
        echo "Deleting s3://${BUCKET}/${STATE_KEY}"
        aws s3api delete-object --bucket "${BUCKET}" --key "${STATE_KEY}" >/dev/null
        if aws s3api head-object --bucket "${BUCKET}" --key "${STATE_KEY}" >/dev/null 2>&1; then
            echo "ERROR: AWS state object still exists after delete: s3://${BUCKET}/${STATE_KEY}" >&2
            exit 1
        fi
        echo "Deleted AWS per-run Terraform state object"
        ;;
    azure)
        ACCOUNT="${AZURE_STORAGE_ACCOUNT:?AZURE_STORAGE_ACCOUNT is required}"
        CONTAINER="${AZURE_TFSTATE_CONTAINER:-tfstate}"
        echo "Deleting wasb://${ACCOUNT}/${CONTAINER}/${STATE_KEY}"

        AUTH_ARGS=()
        if [ -n "${AZURE_STORAGE_KEY:-}" ]; then
            AUTH_ARGS=(--account-key "${AZURE_STORAGE_KEY}")
        else
            AUTH_ARGS=(--auth-mode login)
        fi

        EXISTS="$(
            az storage blob exists \
                --account-name "${ACCOUNT}" \
                --container-name "${CONTAINER}" \
                --name "${STATE_KEY}" \
                "${AUTH_ARGS[@]}" \
                --query exists -o tsv 2>/dev/null || echo "false"
        )"
        if [ "${EXISTS}" = "true" ]; then
            az storage blob delete \
                --account-name "${ACCOUNT}" \
                --container-name "${CONTAINER}" \
                --name "${STATE_KEY}" \
                "${AUTH_ARGS[@]}" >/dev/null
        else
            echo "Azure state blob already absent; nothing to delete"
        fi

        EXISTS_AFTER="$(
            az storage blob exists \
                --account-name "${ACCOUNT}" \
                --container-name "${CONTAINER}" \
                --name "${STATE_KEY}" \
                "${AUTH_ARGS[@]}" \
                --query exists -o tsv 2>/dev/null || echo "false"
        )"
        if [ "${EXISTS_AFTER}" = "true" ]; then
            echo "ERROR: Azure state blob still exists after delete: ${ACCOUNT}/${CONTAINER}/${STATE_KEY}" >&2
            exit 1
        fi
        echo "Deleted Azure per-run Terraform state blob"
        ;;
    *)
        echo "Unknown provider: ${PROVIDER} (expected aws or azure)" >&2
        exit 2
        ;;
esac
