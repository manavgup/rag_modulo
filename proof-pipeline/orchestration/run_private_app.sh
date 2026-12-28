#!/usr/bin/env bash
# Future authorized execution on a disposable, private VM only. This performs
# actual startup/auth/application acceptance; no Azure API or cleanup bypass.
set -euo pipefail
umask 077
: "${PRODUCT_DIR:?exact private materialized product}"
: "${PROOF_DIR:?exact pinned proof source checkout}"
: "${HARNESS_DIR:?exact #856 checkout}"
: "${BUNDLE_DIR:?private orchestration root}"
: "${STAGING_BUNDLE_DIR:?existing private staging bundle root}"
: "${RAG_STAGING_ENV:?private env}"
: "${RAG_MODEL_ASSETS:?pinned assets}"
: "${KEYCLOAK_DIGEST:?approved exact digest}"
: "${IDP_STATE_DIR:?generated private IdP state}"
: "${PRIVATE_BUILD_RECEIPT:?verified private build receipt}"
: "${RAG_CLOUD_TEST_DEADLINE_EPOCH_MS:?absolute user-approved run deadline}"
: "${RAG_CLOUD_REPORT_DIR:?private full-source report folder}"
: "${RAG_CLOUD_EVIDENCE_DIR:?fresh empty private evidence folder}"
: "${RAG_PROOF_KNOWN_TEST_CREDENTIAL_FILE:?operator-controlled private negative fixture}"
: "${RAG_CLOUD_PROVIDER:?exact azure or aws provider label}"
[[ "$RAG_CLOUD_PROVIDER" == azure || "$RAG_CLOUD_PROVIDER" == aws ]]
[[ "$RAG_CLOUD_TEST_DEADLINE_EPOCH_MS" =~ ^[0-9]+$ ]]
# All provider-independent tests must finish before independent TTL deletion.
# Exit if budget/time is insufficient; do not extend lease.
deadline_s=$((RAG_CLOUD_TEST_DEADLINE_EPOCH_MS/1000))
remaining() { local now; now=$(date +%s); (( deadline_s>now+10 )) || { echo 'Approved test deadline reached' >&2; return 1; }; echo $((deadline_s-now)); }
bounded() { local max=$1;shift;local n;n=$(remaining);(( n>max )) && n=$max; timeout --foreground "$n" "$@"; }
tree=$(python3 "$BUNDLE_DIR/orchestration/guest_contract.py" product "$PRODUCT_DIR")
python3 "$BUNDLE_DIR/orchestration/guest_contract.py" proof "$PROOF_DIR" >/dev/null
python3 "$BUNDLE_DIR/orchestration/guest_contract.py" harness "$HARNESS_DIR" >/dev/null
export RAG_BACKEND_IMAGE="rag-modulo/backend:$tree" RAG_FRONTEND_IMAGE="rag-modulo/frontend:$tree" RAG_GENERATION_IMAGE="rag-modulo/generation:$tree"
export RAG_EMBEDDING_PROOF_SCRIPT="$PROOF_DIR/frontend/e2e/smoke/serve-qwen.py"
export RAG_STAGING_ENV RAG_MODEL_ASSETS
# Compose substitutes required OIDC fields before overlay merge; export only
# the exact generated local IdP fields without evaluating shell content.
[[ $(stat -c %a "$IDP_STATE_DIR/idp.private.env") == 600 ]]
while IFS='=' read -r key value; do
  case "$key" in OIDC_DISCOVERY_ENDPOINT|OIDC_AUTH_URL|OIDC_TOKEN_URL|OIDC_USERINFO_ENDPOINT|IBM_CLIENT_ID|IBM_CLIENT_SECRET) export "$key=$value";; *) exit 1;; esac
done < "$IDP_STATE_DIR/idp.private.env"
export COMPOSE_PROFILES=""
: "${RAG_POSTGRES_IMAGE:?approved pinned digest}"
: "${RAG_ETCD_IMAGE:?approved pinned digest}"
: "${RAG_MILVUS_IMAGE:?approved pinned digest}"
: "${RAG_MLFLOW_IMAGE:?approved pinned digest}"
export RAG_POSTGRES_IMAGE RAG_ETCD_IMAGE RAG_MILVUS_IMAGE RAG_MLFLOW_IMAGE
cd "$PRODUCT_DIR"
export RAG_CLOUD_PRODUCT_SHA="$(git rev-parse HEAD)"
python - "$PRIVATE_BUILD_RECEIPT" "$RAG_CLOUD_PRODUCT_SHA" "$tree" "$RAG_BACKEND_IMAGE" "$RAG_FRONTEND_IMAGE" "$RAG_GENERATION_IMAGE" <<'PY'
import json,pathlib,subprocess,sys
path,sha,tree,*images=sys.argv[1:]
r=json.loads(pathlib.Path(path).read_text())
assert r["product_sha"]==sha and r["product_tree"]==tree and set(r["image_ids"])==set(images)
for name in images:assert r["image_ids"][name]==subprocess.check_output(["docker","image","inspect","--format","{{.Id}}",name],text=True).strip()
PY
compose=(docker compose --env-file "$RAG_STAGING_ENV" -p rag-proof-oidc647 -f docker-compose-infra.yml -f docker-compose-infra.codespaces.yml -f "$STAGING_BUNDLE_DIR/private-staging.override.yml" -f "$IDP_STATE_DIR/idp.override.private.json")
"${compose[@]}" config --format json | python "$BUNDLE_DIR/orchestration/check_private_compose.py" "$KEYCLOAK_DIGEST"
bounded 600 "${compose[@]}" up -d --wait --wait-timeout 600
bounded 180 python "$STAGING_BUNDLE_DIR/check-private-staging-infra.py" --repo "$PRODUCT_DIR" --overlay "$STAGING_BUNDLE_DIR/private-staging.override.yml" --env-file "$RAG_STAGING_ENV" --project rag-proof-oidc647 --timeout 120
# Normal product provider service, exact disposable model config only. No user
# creation or mock auth. Real first user comes from genuine OIDC login.
bounded 180 "${compose[@]}" exec -T backend python -c "$(cat "$BUNDLE_DIR/orchestration/provision_local_provider.py")"
export RAG_CLOUD_UI_ORIGIN=http://localhost:3000 RAG_CLOUD_TEST_USER_EMAIL=rag-proof@example.com
export RAG_PROOF_LOGIN_FILE="$IDP_STATE_DIR/idp-login.private.json" RAG_PROOF_FRONTEND_DIR="$HARNESS_DIR/frontend"
export RAG_PROOF_EXPIRED_SESSION_FILE="$IDP_STATE_DIR/expired-session.private.json"
export RAG_PROOF_PRODUCT_TREE="$tree" RAG_PROOF_IDP_IMAGE_DIGEST="$KEYCLOAK_DIGEST"
export RAG_PROOF_IDP_EVIDENCE="$IDP_STATE_DIR/actual-idp-evidence.json"
export RAG_CLOUD_STORAGE_STATE="$IDP_STATE_DIR/app-session.private.json"
export RAG_CLOUD_NEGATIVE_TOKENS_FILE="$IDP_STATE_DIR/negative-controls.private.json"
# Locked frontend Playwright/Chromium must already be available on operator host.
bounded 240 node "$BUNDLE_DIR/orchestration/capture_authenticated_session.cjs" short
bounded 60 python "$BUNDLE_DIR/orchestration/extend_private_idp_session.py" --admin "$IDP_STATE_DIR/idp-admin.private.json" --expired "$RAG_PROOF_EXPIRED_SESSION_FILE" --deadline-epoch "$deadline_s"
bounded 90 node "$BUNDLE_DIR/orchestration/capture_authenticated_session.cjs" long
# Full exact publisher sources; no extracts, no report artifacts or token logs.
bounded 240 node "$HARNESS_DIR/frontend/e2e/cloud/annual-acceptance.cjs" fetch-sources
bounded 120 node "$HARNESS_DIR/frontend/e2e/cloud/annual-acceptance.cjs" verify-sources
bounded 10800 node "$HARNESS_DIR/frontend/e2e/cloud/annual-acceptance.cjs" run
bounded 300 "${compose[@]}" exec -T backend python -c "$(cat "$HARNESS_DIR/frontend/e2e/cloud/verify-stored-reports.py")" "$(cat "$HARNESS_DIR/frontend/e2e/cloud/annual-reports.json")" < "$RAG_CLOUD_EVIDENCE_DIR/browser-results.json" | tee "$RAG_CLOUD_EVIDENCE_DIR/independent-storage-summary.log"
# Preserve private sanitized evidence only. Independent provider teardown is
# mandatory, even on failure. This script does not claim or perform it.
echo 'Actual app/browser/storage acceptance returned success; provider teardown and review still required.'
