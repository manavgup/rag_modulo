#!/usr/bin/env bash
# Future operator-only execution on authorized disposable private VM or
# approved private build host. No Azure API, no provider allocation.
set -euo pipefail
umask 077
: "${PRODUCT_DIR:?exact materialized private product}"
: "${PROOF_DIR:?exact complete proof source checkout}"
: "${HARNESS_DIR:?exact #856 harness checkout}"
: "${BUNDLE_DIR:?cloud-azure-first-private bundle path}"
: "${STAGING_BUNDLE_DIR:?existing private-staging bundle path}"
: "${RAG_STAGING_ENV:?private mode-0600 environment file}"
: "${RAG_MODEL_ASSETS:?fresh private model asset directory}"
: "${KEYCLOAK_DIGEST:?approved architecture-specific digest}"
: "${IDP_STATE_DIR:?private IdP input directory mode 0700}"
: "${PRIVATE_BUILD_RECEIPT:?new private build result file}"
tree=$(python3 "$BUNDLE_DIR/orchestration/guest_contract.py" product "$PRODUCT_DIR")
python3 "$BUNDLE_DIR/orchestration/guest_contract.py" proof "$PROOF_DIR" >/dev/null
python3 "$BUNDLE_DIR/orchestration/guest_contract.py" harness "$HARNESS_DIR" >/dev/null
[[ "$KEYCLOAK_DIGEST" =~ ^[0-9a-f]{64}$ ]]
[[ $(stat -c %a "$RAG_STAGING_ENV") == 600 ]]
[[ $(stat -c %a "$IDP_STATE_DIR") == 700 ]]
[[ $(id -u) == 1000 ]] || { echo 'Private container bind mount owner must be UID 1000'; exit 1; }
# Exact original product Dockerfiles and digest-tagged local proof images.
cd "$PRODUCT_DIR"
export RAG_BACKEND_IMAGE="rag-modulo/backend:$tree"
export RAG_FRONTEND_IMAGE="rag-modulo/frontend:$tree"
export RAG_GENERATION_IMAGE="rag-modulo/generation:$tree"
docker build --platform linux/amd64 -f backend/Dockerfile.backend -t "$RAG_BACKEND_IMAGE" .
docker build --platform linux/amd64 -f frontend/Dockerfile.frontend -t "$RAG_FRONTEND_IMAGE" frontend
docker build --platform linux/amd64 --build-arg "BASE_IMAGE=$RAG_BACKEND_IMAGE" -f "$PROOF_DIR/frontend/e2e/smoke/Dockerfile.generation-proof" -t "$RAG_GENERATION_IMAGE" "$PROOF_DIR/frontend"
# Actual pinned model bytes; original script verifies exact hashes.
ATLAS_DOCLING_ASSETS="$RAG_MODEL_ASSETS" python "$PROOF_DIR/frontend/e2e/smoke/prefetch-enabled-docling.py"
export RAG_EMBEDDING_PROOF_SCRIPT="$PROOF_DIR/frontend/e2e/smoke/serve-qwen.py"
python "$BUNDLE_DIR/orchestration/prepare_private_idp.py" --state-dir "$IDP_STATE_DIR" --keycloak-digest "$KEYCLOAK_DIGEST"
# Compose substitutes required OIDC fields before overlay merge; export only
# the exact generated local IdP fields without evaluating shell content.
[[ $(stat -c %a "$IDP_STATE_DIR/idp.private.env") == 600 ]]
while IFS='=' read -r key value; do
  case "$key" in OIDC_DISCOVERY_ENDPOINT|OIDC_AUTH_URL|OIDC_TOKEN_URL|OIDC_USERINFO_ENDPOINT|IBM_CLIENT_ID|IBM_CLIENT_SECRET) export "$key=$value";; *) exit 1;; esac
done < "$IDP_STATE_DIR/idp.private.env"
# Authentication resolution must already be present in the reviewed product.
# Never patch product configuration in the guest, and never expose auth details.
# The app-only browser and backend must resolve the genuine IdP to the same
# private name. Operator configures host /etc/hosts (no public DNS).
python - <<'PY'
import socket
assert {x[4][0] for x in socket.getaddrinfo("idp.rag-proof.test",8180,type=socket.SOCK_STREAM)}=={"127.0.0.1"}
PY
export COMPOSE_PROFILES=""
: "${RAG_POSTGRES_IMAGE:?approved pinned digest}"
: "${RAG_ETCD_IMAGE:?approved pinned digest}"
: "${RAG_MILVUS_IMAGE:?approved pinned digest}"
: "${RAG_MLFLOW_IMAGE:?approved pinned digest}"
export RAG_STAGING_ENV RAG_MODEL_ASSETS RAG_POSTGRES_IMAGE RAG_ETCD_IMAGE RAG_MILVUS_IMAGE RAG_MLFLOW_IMAGE
# Use existing private staging path and named managed volumes, fresh project.
compose=(docker compose --env-file "$RAG_STAGING_ENV" -p rag-proof-oidc647 -f docker-compose-infra.yml -f docker-compose-infra.codespaces.yml -f "$STAGING_BUNDLE_DIR/private-staging.override.yml" -f "$IDP_STATE_DIR/idp.override.private.json")
"${compose[@]}" config --format json | python "$BUNDLE_DIR/orchestration/check_private_compose.py" "$KEYCLOAK_DIGEST"
# Build receipt contains only hashes, never raw Compose, credentials or JWT.
python - "$PRIVATE_BUILD_RECEIPT" "$(git rev-parse HEAD)" "$tree" "$RAG_BACKEND_IMAGE" "$RAG_FRONTEND_IMAGE" "$RAG_GENERATION_IMAGE" <<'PY'
import json,os,subprocess,sys
file,sha,tree,*images=sys.argv[1:]
obj={"product_sha":sha,"product_tree":tree,"image_ids":{x:subprocess.check_output(["docker","image","inspect","--format","{{.Id}}",x],text=True).strip() for x in images}}
fd=os.open(file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,"w") as f:json.dump(obj,f)
PY
# Explicit next operator command after reviewed build/config and fresh stack:
# "${compose[@]}" up -d --wait --wait-timeout 600
# "${compose[@]}" exec -T backend python -c "$(cat "$BUNDLE_DIR/orchestration/provision_local_provider.py")"
# Actual readiness, authentic local login, #856 browser+storage evidence follow.
echo "Build and private config ready; stack startup and actual authentication not claimed."
