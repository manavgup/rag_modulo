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

# Fail closed: only treat AWS head-object failures as "absent" for Not Found / 404 / NoSuchKey.
aws_object_absent() {
    local bucket="$1"
    local key="$2"
    local err_file head_rc
    err_file="$(mktemp)"
    set +e
    aws s3api head-object --bucket "${bucket}" --key "${key}" >/dev/null 2>"${err_file}"
    head_rc=$?
    set -e
    if [ "${head_rc}" -eq 0 ]; then
        rm -f "${err_file}"
        return 1 # present
    fi
    if grep -Eqi '404|Not[[:space:]]*Found|NoSuchKey' "${err_file}"; then
        rm -f "${err_file}"
        return 0 # absent
    fi
    echo "ERROR: failed to verify AWS state object absence for s3://${bucket}/${key}" >&2
    cat "${err_file}" >&2 || true
    rm -f "${err_file}"
    exit 1
}

# Fail closed: az storage blob exists must return exactly true/false; any other outcome is fatal.
azure_blob_exists() {
    local account="$1"
    local container="$2"
    local name="$3"
    shift 3
    local err_file out exists_rc
    err_file="$(mktemp)"
    set +e
    out="$(
        az storage blob exists \
            --account-name "${account}" \
            --container-name "${container}" \
            --name "${name}" \
            "$@" \
            --query exists -o tsv 2>"${err_file}"
    )"
    exists_rc=$?
    set -e
    if [ "${exists_rc}" -ne 0 ]; then
        echo "ERROR: az storage blob exists failed for ${account}/${container}/${name}" >&2
        cat "${err_file}" >&2 || true
        rm -f "${err_file}"
        exit 1
    fi
    rm -f "${err_file}"
    case "${out}" in
        true | false)
            printf '%s\n' "${out}"
            ;;
        *)
            echo "ERROR: unexpected az storage blob exists output for ${account}/${container}/${name}: '${out}'" >&2
            exit 1
            ;;
    esac
}

case "${PROVIDER}" in
    aws)
        BUCKET="${AWS_TFSTATE_BUCKET:?AWS_TFSTATE_BUCKET is required}"
        echo "Deleting s3://${BUCKET}/${STATE_KEY}"
        aws s3api delete-object --bucket "${BUCKET}" --key "${STATE_KEY}" >/dev/null
        if ! aws_object_absent "${BUCKET}" "${STATE_KEY}"; then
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

        EXISTS="$(azure_blob_exists "${ACCOUNT}" "${CONTAINER}" "${STATE_KEY}" "${AUTH_ARGS[@]}")"
        if [ "${EXISTS}" = "true" ]; then
            az storage blob delete \
                --account-name "${ACCOUNT}" \
                --container-name "${CONTAINER}" \
                --name "${STATE_KEY}" \
                "${AUTH_ARGS[@]}" >/dev/null
        else
            echo "Azure state blob already absent; nothing to delete"
        fi

        EXISTS_AFTER="$(azure_blob_exists "${ACCOUNT}" "${CONTAINER}" "${STATE_KEY}" "${AUTH_ARGS[@]}")"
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
