#!/usr/bin/env bash
# Operator command after exact VM runtime bootstrap; no public app or UI handoff.
set -euo pipefail
umask 077
: "${BUNDLE_DIR:?private transfer bundle root}"
: "${PRIVATE_DESTINATION:?restored exact product/proof/harness parent}"
: "${PRIVATE_RUNTIME_DIR:?new private runtime directory}"
: "${PRIVATE_TOOL_DIR:?private tool runtime from VM bootstrap}"
: "${RAG_CLOUD_PROVIDER:?azure or aws}"
: "${RAG_CLOUD_TEST_DEADLINE_EPOCH_MS:?absolute approved earlier-than-cleanup deadline}"
[[ "$RAG_CLOUD_PROVIDER" == azure || "$RAG_CLOUD_PROVIDER" == aws ]]
case "${RAG_CLOUD_PROVIDER:?exact azure or aws label}" in azure) expected_user=ragrunner;; aws) expected_user=ubuntu;; *) exit 1;; esac
[[ $(id -un) == "$expected_user" && $(id -u) == 1000 ]]
[[ ! -e "$PRIVATE_RUNTIME_DIR" ]]
mkdir -m 700 "$PRIVATE_RUNTIME_DIR"
mkdir -m 700 "$PRIVATE_RUNTIME_DIR/idp" "$PRIVATE_RUNTIME_DIR/reports" "$PRIVATE_RUNTIME_DIR/evidence"
export PATH="$PRIVATE_TOOL_DIR/node-v24.24.0-linux-x64/bin:$PATH"
docker info --format '{{.ServerVersion}}' >/dev/null
export PRODUCT_DIR="$PRIVATE_DESTINATION/product" PROOF_DIR="$PRIVATE_DESTINATION/proof" HARNESS_DIR="$PRIVATE_DESTINATION/harness"
export STAGING_BUNDLE_DIR="$BUNDLE_DIR/private-staging"
python3 "$BUNDLE_DIR/orchestration/prepare_app_inputs.py" --product "$PRODUCT_DIR" --state-dir "$PRIVATE_RUNTIME_DIR"
export RAG_STAGING_ENV="$PRIVATE_RUNTIME_DIR/staging.private.env" RAG_MODEL_ASSETS="$PRIVATE_RUNTIME_DIR/model-assets"
export IDP_STATE_DIR="$PRIVATE_RUNTIME_DIR/idp" PRIVATE_BUILD_RECEIPT="$PRIVATE_RUNTIME_DIR/build-receipt.json"
export RAG_CLOUD_REPORT_DIR="$PRIVATE_RUNTIME_DIR/reports" RAG_CLOUD_EVIDENCE_DIR="$PRIVATE_RUNTIME_DIR/evidence"
export RAG_PROOF_KNOWN_TEST_CREDENTIAL_FILE="$PRIVATE_RUNTIME_DIR/known-test-credential.private.json"
while IFS='=' read -r key value; do
 case "$key" in KEYCLOAK_DIGEST|RAG_POSTGRES_IMAGE|RAG_ETCD_IMAGE|RAG_MILVUS_IMAGE|RAG_MLFLOW_IMAGE) export "$key=$value";; *) exit 1;; esac
done < "$PRIVATE_RUNTIME_DIR/runtime-pins.env"
# Build also bounded by the same lease; no owner UI until real app auth is proven.
n=$((RAG_CLOUD_TEST_DEADLINE_EPOCH_MS/1000-$(date +%s)))
(( n>60 )) || { echo 'Insufficient time'; exit 1; }
timeout --foreground "$n" bash "$BUNDLE_DIR/orchestration/build_private_app.sh"
n=$((RAG_CLOUD_TEST_DEADLINE_EPOCH_MS/1000-$(date +%s)))
(( n>60 )) || { echo 'Insufficient time'; exit 1; }
timeout --foreground "$n" bash "$BUNDLE_DIR/orchestration/run_private_app.sh"
echo 'App proof run returned success; independent provider teardown and evidence review still pending.'
