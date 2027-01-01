#!/usr/bin/env bash
# =============================================================================
# RAG Modulo Cloud E2E Acceptance
# Deploys RAG Modulo on the provisioned VM, then drives the real UI:
# collections -> PDF upload -> ingestion -> search with citations -> screenshots.
# Any failed step exits non-zero.
# =============================================================================
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLOUD_E2E_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${CLOUD_E2E_DIR}/.." && pwd)"

CLOUD_PROVIDER="${CLOUD_PROVIDER:?CLOUD_PROVIDER is required}"
RUN_ID="${RUN_ID:-unknown}"
GITHUB_SHA="${GITHUB_SHA:-unknown}"
EVIDENCE_DIR="$(realpath -m "${EVIDENCE_DIR:-evidence/${CLOUD_PROVIDER}}")"
VM_IP="${VM_IP:-${INSTANCE_IP:-}}"
SSH_USER="${SSH_USER:-}"
SSH_KEY_FILE="${SSH_KEY_FILE:-}"
PLAYWRIGHT_DIR="${PLAYWRIGHT_DIR:-/tmp/cloud-e2e-playwright}"

BACKEND_IMAGE="${BACKEND_IMAGE:-ghcr.io/manavgup/rag_modulo/backend:latest}"
FRONTEND_IMAGE="${FRONTEND_IMAGE:-ghcr.io/manavgup/rag_modulo/frontend:latest}"
CANDIDATE_SHA="${CANDIDATE_SHA:-}"
CANDIDATE_LOCK_SHA="${CANDIDATE_LOCK_SHA:-}"
GENERATION_MODEL="Qwen/Qwen3-1.7B"
EMBEDDING_MODEL="Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_DIM=1024

CLOUD_INIT_TIMEOUT="${CLOUD_INIT_TIMEOUT:-600}"
APP_HEALTH_TIMEOUT="${APP_HEALTH_TIMEOUT:-900}"
INGESTION_TIMEOUT="${INGESTION_TIMEOUT:-7200}"

MANIFEST_FILE="${CLOUD_E2E_DIR}/annual-reports.json"
RESULTS_FILE="${EVIDENCE_DIR}/acceptance-results.json"
WORK_DIR="$(mktemp -d /tmp/cloud-e2e.XXXXXX)"
STAGE="preflight"
FAILURE_REASON=""
TUNNEL_PID=""
DEPLOYED=0
MODELS_PID=""

mkdir -p "${EVIDENCE_DIR}/screenshots" "${EVIDENCE_DIR}/searches" "${EVIDENCE_DIR}/logs" "${WORK_DIR}/pdfs"

log() { echo "[$(date -u +%H:%M:%S)] $*"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

update_results() {
    jq "$@" "${RESULTS_FILE}" > "${RESULTS_FILE}.tmp"
    mv "${RESULTS_FILE}.tmp" "${RESULTS_FILE}"
}

fail() {
    FAILURE_REASON="$1"
    log "FAIL [${STAGE}]: $1"
    exit 1
}

SSH_OPTS=(-i "${SSH_KEY_FILE}" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
    -o LogLevel=ERROR -o ConnectTimeout=15 -o ServerAliveInterval=20 -o ServerAliveCountMax=6
    -o BatchMode=yes)

remote() { ssh -n "${SSH_OPTS[@]}" "${SSH_USER}@${VM_IP}" "$@"; }
remote_stdin() { ssh "${SSH_OPTS[@]}" "${SSH_USER}@${VM_IP}" "$@"; }

retry() {
    local attempts="$1" attempt
    shift
    for ((attempt = 1; attempt <= attempts; attempt++)); do
        if "$@"; then return 0; fi
        log "Attempt ${attempt}/${attempts} failed"
        if [ "${attempt}" -lt "${attempts}" ]; then sleep $((attempt * 10)); fi
    done
    return 1
}

capture_stack_logs() {
    [ "${DEPLOYED}" = 1 ] || return 0
    timeout 90 ssh -n "${SSH_OPTS[@]}" "${SSH_USER}@${VM_IP}" \
        'cd ~/rag-e2e && sudo docker compose ps -a
         sudo docker compose logs --no-color backend 2>&1 | awk "/sqlalchemy/ {sql=1; next} /[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9:]{8}|INFO:|ERROR:|WARNING:/ {sql=0} !sql" | grep -Ev "api_key|WatsonX not configured - skipping|file_management.database - INFO|core.mock_auth - INFO|core.authentication_middleware - INFO|websocket_router - INFO|docling_core.types.doc.document - INFO|Local embedding request completed|GET /api/health|GET /api/collections/[0-9a-f-]+ HTTP" | tail -n 1500
         sudo docker compose logs --no-color --tail 60 embedding-server generation-server milvus frontend' \
        > "${EVIDENCE_DIR}/logs/stack.log" 2>&1 || true
}

on_exit() {
    local code=$?
    set +e
    [ -n "${TUNNEL_PID}" ] && kill "${TUNNEL_PID}" 2>/dev/null
    [ -n "${MODELS_PID}" ] && kill "${MODELS_PID}" 2>/dev/null
    capture_stack_logs
    local status
    status="$(jq -r '.overall_status // "FAILED"' "${RESULTS_FILE}" 2>/dev/null || echo FAILED)"
    if [ "${code}" -ne 0 ] || [ "${status}" != "PASSED" ]; then
        [ "${code}" -eq 0 ] && code=1
        update_results --arg reason "${FAILURE_REASON:-Stage ${STAGE} failed (exit ${code})}" \
            --arg stage "${STAGE}" --arg at "$(now)" \
            '.overall_status = "FAILED"
             | .failure_reason = (.failure_reason // $reason)
             | .failed_stage = (.failed_stage // $stage)
             | .metadata.completed_at = $at'
        log "Acceptance FAILED: $(jq -r '.failure_reason' "${RESULTS_FILE}")"
    fi
    rm -rf "${WORK_DIR}"
    exit "${code}"
}

jq -n --arg run_id "${RUN_ID}" --arg sha "${GITHUB_SHA}" --arg cloud "${CLOUD_PROVIDER}" \
    --arg ip "${VM_IP}" --arg at "$(now)" \
    '{metadata: {run_id: $run_id, github_sha: $sha, cloud_provider: $cloud, vm_ip: $ip, started_at: $at},
      overall_status: "RUNNING", steps: []}' > "${RESULTS_FILE}"
trap on_exit EXIT
trap 'FAILURE_REASON="Acceptance run was terminated during ${STAGE}"; exit 143' TERM INT
trap 'FAILURE_REASON="${FAILURE_REASON:-Command failed at line ${LINENO}: ${BASH_COMMAND}}"' ERR

STEP_STARTED=${SECONDS}
step_done() {
    local seconds=$((SECONDS - STEP_STARTED))
    STEP_STARTED=${SECONDS}
    update_results --arg s "$1" --arg at "$(now)" --argjson secs "${seconds}" \
        '.steps += [{name: $s, status: "PASSED", at: $at, seconds: $secs}]'
    log "PASS: $1 (${seconds}s)"
}

# -----------------------------------------------------------------------------
log "Starting ${CLOUD_PROVIDER} acceptance for run ${RUN_ID} on ${VM_IP:-<unset>}"
[ -n "${VM_IP}" ] || fail "VM_IP is not set"
[ -n "${SSH_USER}" ] || fail "SSH_USER is not set"
[ -s "${SSH_KEY_FILE}" ] || fail "SSH key file is missing"
[ -d "${PLAYWRIGHT_DIR}/node_modules/playwright" ] || fail "Playwright is not installed in ${PLAYWRIGHT_DIR}"

jq -e '[.documents[] | "\(.company):\(.year)"] | sort == ["IBM:2024","IBM:2025","RBC:2024","RBC:2025"]' \
    "${MANIFEST_FILE}" > /dev/null || fail "Manifest must list IBM and RBC 2024 and 2025 reports"

if [ -n "$CANDIDATE_SHA" ]; then
    [[ "$CANDIDATE_SHA" =~ ^[0-9a-f]{40}$ ]] || fail "Invalid candidate SHA"
    [[ "$CANDIDATE_LOCK_SHA" =~ ^[0-9a-f]{64}$ ]] || fail "Invalid candidate lock hash"
    [[ "$BACKEND_IMAGE" =~ ^ghcr\.io/manavgup/rag_modulo/backend@sha256:[0-9a-f]{64}$ ]] \
        || fail "Candidate backend image must be digest pinned"
    [[ "$FRONTEND_IMAGE" =~ ^ghcr\.io/manavgup/rag_modulo/frontend@sha256:[0-9a-f]{64}$ ]] \
        || fail "Candidate frontend image must be digest pinned"
    update_results --arg sha "$CANDIDATE_SHA" --arg lock "$CANDIDATE_LOCK_SHA" \
        --arg backend "$BACKEND_IMAGE" --arg frontend "$FRONTEND_IMAGE" \
        '.metadata.candidate = {sha:$sha,lock_sha256:$lock,backend_image:$backend,frontend_image:$frontend,authentication_bypassed:true}'
fi
log "Using local generation model ${GENERATION_MODEL} and embedding model ${EMBEDDING_MODEL} (${EMBEDDING_DIM} dims)"
step_done "preflight"

# -----------------------------------------------------------------------------
STAGE="document-verification"
jq -c '.documents[]' "${MANIFEST_FILE}" > "${WORK_DIR}/docs.jsonl"
VERIFIED='[]'
while IFS= read -r doc; do
    filename="$(jq -r .filename <<< "${doc}")"
    url="$(jq -r .url <<< "${doc}")"
    expected_sha="$(jq -r .sha256 <<< "${doc}")"
    expected_bytes="$(jq -r .bytes <<< "${doc}")"
    target="${WORK_DIR}/pdfs/${filename}"
    log "Downloading ${filename}"
    curl -fsSL --retry 4 --retry-delay 5 --max-time 180 --proto '=https' --proto-redir '=https' \
        -A 'Mozilla/5.0 (X11; Linux x86_64) rag-modulo-e2e' -o "${target}" "${url}" \
        || fail "Download failed for ${filename}"
    actual_sha="$(sha256sum "${target}" | cut -d' ' -f1)"
    actual_bytes="$(stat -c %s "${target}")"
    [ "${actual_sha}" = "${expected_sha}" ] || fail "SHA256 mismatch for ${filename}: ${actual_sha}"
    [ "${actual_bytes}" = "${expected_bytes}" ] || fail "Size mismatch for ${filename}: ${actual_bytes}"
    [ "$(head -c 4 "${target}")" = "%PDF" ] || fail "${filename} is not a PDF"
    VERIFIED="$(jq -c --argjson d "${doc}" '. + [($d | {company, year, filename, url, bytes, pages, sha256, verified: true})]' <<< "${VERIFIED}")"
done < "${WORK_DIR}/docs.jsonl"
update_results --argjson docs "${VERIFIED}" \
    '.document_verification = {status: "PASSED", verified_documents: ($docs | length), total_documents: 4, documents: $docs}'
step_done "document-verification"

# -----------------------------------------------------------------------------
STAGE="cloud-init"
log "Waiting for SSH, cloud-init, and Docker on ${SSH_USER}@${VM_IP}"
deadline=$((SECONDS + CLOUD_INIT_TIMEOUT))
auth_failures=0
while :; do
    probe_code=0
    probe="$(remote 'if test -s ~/e2e/cloud-init-ready.json && sudo docker compose version > /dev/null 2>&1; then echo READY; else cloud-init status 2>&1 || true; sudo tail -n 1 /var/log/cloud-init-output.log 2>/dev/null || true; fi' 2>&1)" || probe_code=$?
    if [ "${probe_code}" -eq 0 ] && [ "${probe}" = "READY" ]; then
        break
    fi
    probe_line="$(tr '\n' ' ' <<< "${probe}" | cut -c1-300)"
    if [ "${probe_code}" -eq 255 ]; then
        log "SSH not ready: ${probe_line}"
        if [[ "${probe}" == *"Permission denied"* ]]; then
            auth_failures=$((auth_failures + 1))
        fi
    else
        log "Waiting for cloud-init: ${probe_line}"
    fi
    finished=0
    if [ "${probe_code}" -eq 0 ] && grep -Eq '^status: (done|error|disabled)' <<< "${probe}"; then
        finished=1
    fi
    if [ "${finished}" -eq 1 ] || [ "${auth_failures}" -ge 6 ] || [ "${SECONDS}" -ge "${deadline}" ]; then
        {
            ssh -n -v -o LogLevel=DEBUG1 "${SSH_OPTS[@]}" "${SSH_USER}@${VM_IP}" true 2>&1 | tail -n 40 || true
            remote 'cloud-init status --long; sudo tail -n 100 /var/log/cloud-init-output.log' 2>&1 || true
        } > "${EVIDENCE_DIR}/logs/cloud-init.log"
        tail -n 60 "${EVIDENCE_DIR}/logs/cloud-init.log"
        fail "Cloud-init/Docker not ready on ${VM_IP}: ${probe_line}"
    fi
    sleep 10
done
remote 'cat ~/e2e/cloud-init-ready.json' > "${EVIDENCE_DIR}/cloud-init-ready.json"
jq -e --arg run "${RUN_ID}" --arg sha "${GITHUB_SHA}" '.run_id == $run and .github_sha == $sha and .ready' \
    "${EVIDENCE_DIR}/cloud-init-ready.json" > /dev/null || fail "Cloud-init marker does not match this run"
remote 'cloud-init status --long; sudo tail -n 100 /var/log/cloud-init-output.log' \
    > "${EVIDENCE_DIR}/logs/cloud-init.log" 2>&1 || true
step_done "cloud-init"

# -----------------------------------------------------------------------------
STAGE="deploy"
log "Deploying RAG Modulo stack"
MODEL_THREADS="$(remote nproc)"
[[ "${MODEL_THREADS}" =~ ^[0-9]+$ ]] || fail "Could not read the VM CPU count"
log "VM has ${MODEL_THREADS} vCPUs"
# Bound concurrent Docling parsers and partition CPU threads so two converts
# do not each claim every vCPU (issue #869).
INGESTION_FILE_CONCURRENCY="${INGESTION_FILE_CONCURRENCY:-2}"
[[ "${INGESTION_FILE_CONCURRENCY}" =~ ^[0-9]+$ ]] && [[ "${INGESTION_FILE_CONCURRENCY}" -ge 1 ]] \
    || fail "INGESTION_FILE_CONCURRENCY must be a positive integer"
DOCLING_NUM_THREADS=$((MODEL_THREADS / INGESTION_FILE_CONCURRENCY))
if [[ "${DOCLING_NUM_THREADS}" -lt 1 ]]; then
    DOCLING_NUM_THREADS=1
fi
log "Docling file concurrency=${INGESTION_FILE_CONCURRENCY}, threads per converter=${DOCLING_NUM_THREADS}"
mkdir -p "${WORK_DIR}/stack"
cp "${SCRIPT_DIR}/fetch-models.sh" "${SCRIPT_DIR}/verify-storage.py" "${WORK_DIR}/stack/"
chmod 644 "${WORK_DIR}/stack/verify-storage.py"
if [ -n "$CANDIDATE_SHA" ]; then
    # Only the reviewed harness supplies deployment scripts and Compose input.
    # Candidate application images are used as built, without source overlays
    # or nginx config mounts. Model servers get their own support image.
    python3 "${SCRIPT_DIR}/candidate-compose.py" \
        "${CLOUD_E2E_DIR}/docker-compose.yml" "${WORK_DIR}/stack/docker-compose.yml" \
        || fail "Could not prepare exact-source Compose configuration"
    cat > "${WORK_DIR}/stack/Dockerfile.models" <<'MODELS'
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libcurl4 && rm -rf /var/lib/apt/lists/*
MODELS
else
    cp "${CLOUD_E2E_DIR}/docker-compose.yml" "${WORK_DIR}/stack/docker-compose.yml"
    mkdir -p "${WORK_DIR}/stack/backend"
    (cd "${REPO_ROOT}/backend" && tar --exclude='__pycache__' -cf - main.py healthcheck.py rag_solution auth core cli vectordbs) \
        | tar -C "${WORK_DIR}/stack/backend" -xf -
    # Long-running RAG answers need more than nginx's default 60s proxy timeout.
    # Inject 300s only into location /api/ — never touch location /ws (86400s).
    bash "${SCRIPT_DIR}/prepare-nginx-conf.sh" \
        "${REPO_ROOT}/frontend/default.conf" \
        "${WORK_DIR}/stack/nginx.conf" \
        || fail "Could not prepare nginx config"
fi

(
    umask 077
    cat > "${WORK_DIR}/stack/.env" << EOF
BACKEND_IMAGE=${BACKEND_IMAGE}
FRONTEND_IMAGE=${FRONTEND_IMAGE}
COLLECTIONDB_PASS=$(openssl rand -hex 16)
MINIO_ROOT_PASSWORD=$(openssl rand -hex 16)
JWT_SECRET_KEY=$(openssl rand -hex 32)
MODEL_THREADS=${MODEL_THREADS}
INGESTION_FILE_CONCURRENCY=${INGESTION_FILE_CONCURRENCY}
DOCLING_NUM_THREADS=${DOCLING_NUM_THREADS}
EOF
)
tar -C "${WORK_DIR}/stack" -cf - . | remote_stdin 'mkdir -p ~/rag-e2e && tar -C ~/rag-e2e -xf - && chmod 600 ~/rag-e2e/.env'
rm -f "${WORK_DIR}/stack/.env"
DEPLOYED=1

# Fetch the local models while the container images download.
remote 'cd ~/rag-e2e && bash fetch-models.sh models' > "${WORK_DIR}/models.log" 2>&1 &
MODELS_PID=$!
if [ -n "$CANDIDATE_SHA" ]; then
    retry 3 remote "sudo docker pull --quiet '${BACKEND_IMAGE}' && cd ~/rag-e2e && sudo docker compose pull --quiet postgres minio milvus-etcd milvus frontend" \
        || fail "Candidate image pull failed"
    retry 3 remote 'cd ~/rag-e2e && sudo docker build -f Dockerfile.models -t rag-modulo-cloud-e2e-models:local .' \
        || fail "Model runtime image build failed"
else
    retry 3 remote "sudo docker pull --quiet '${BACKEND_IMAGE}' && cd ~/rag-e2e && sudo docker compose pull --quiet --ignore-buildable" \
        || fail "Docker image pull failed"
fi
models_code=0
wait "${MODELS_PID}" || models_code=$?
MODELS_PID=""
cat "${WORK_DIR}/models.log"
[ "${models_code}" -eq 0 ] || fail "Local model download failed"
step_done "image-and-model-download"
image_lock="$(remote "sudo docker run --rm --entrypoint sha256sum '${BACKEND_IMAGE}' /app/poetry.lock" | cut -d' ' -f1)"
if [ -n "$CANDIDATE_SHA" ]; then
    [ "$image_lock" = "$CANDIDATE_LOCK_SHA" ] || fail "Candidate backend lock hash mismatch"
else
    [ "${image_lock}" = "$(sha256sum "${REPO_ROOT}/poetry.lock" | cut -d' ' -f1)" ] \
        || fail "${BACKEND_IMAGE} was built from a different poetry.lock than this commit"
    retry 3 remote 'cd ~/rag-e2e && sudo docker compose build --quiet backend' || fail "Backend image build failed"
fi
# Cache the Docling and reranker models before the backend starts serving.
retry 3 remote 'cd ~/rag-e2e && sudo docker compose run --rm --no-deps -T backend python -c "
from core.config import get_settings
from docling.datamodel.base_models import InputFormat
from rag_solution.data_ingestion.docling_processor import DoclingProcessor
from sentence_transformers import CrossEncoder
s = get_settings()
DoclingProcessor(s).converter.initialize_pipeline(InputFormat.PDF)
CrossEncoder(s.cross_encoder_model)
print(\"Docling and reranker models ready\")
"' || fail "Could not prepare Docling and reranker models"
if [ -n "$CANDIDATE_SHA" ]; then
    retry 3 remote 'cd ~/rag-e2e && sudo docker compose up -d --no-build' || fail "Candidate docker compose up failed"
    for component in backend frontend; do
        if [ "$component" = backend ]; then ref="$BACKEND_IMAGE"; else ref="$FRONTEND_IMAGE"; fi
        cid="$(remote "cd ~/rag-e2e && sudo docker compose ps -q $component")"
        [ -n "$cid" ] || fail "Missing candidate $component container"
        expected_id="$(remote "sudo docker image inspect --format '{{.Id}}' '$ref'")"
        running_id="$(remote "sudo docker inspect --format '{{.Image}}' '$cid'")"
        revision="$(remote "sudo docker image inspect --format '{{index .Config.Labels \"org.opencontainers.image.revision\"}}' '$ref'")"
        [ "$expected_id" = "$running_id" ] && [ "$revision" = "$CANDIDATE_SHA" ] \
            || fail "Candidate $component image/container identity mismatch"
        log "Verified candidate $component source $revision and running image $running_id"
    done
else
    retry 3 remote 'cd ~/rag-e2e && sudo docker compose up -d' || fail "docker compose up failed"
fi
step_done "deploy"

# -----------------------------------------------------------------------------
STAGE="health"
log "Opening SSH tunnel to the app"
ssh -N "${SSH_OPTS[@]}" -o ExitOnForwardFailure=yes \
    -L 127.0.0.1:13000:127.0.0.1:3000 -L 127.0.0.1:18000:127.0.0.1:8000 \
    "${SSH_USER}@${VM_IP}" < /dev/null &
TUNNEL_PID=$!

APP_URL="http://127.0.0.1:13000"
API_URL="http://127.0.0.1:18000"
deadline=$((SECONDS + APP_HEALTH_TIMEOUT))
while :; do
    kill -0 "${TUNNEL_PID}" 2>/dev/null || fail "SSH tunnel exited"
    backend_code="$(curl -s -o "${WORK_DIR}/health.json" -w '%{http_code}' --max-time 20 "${API_URL}/api/health" || true)"
    frontend_code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "${APP_URL}/" || true)"
    proxy_code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "${APP_URL}/api/health" || true)"
    if [ "${backend_code}" = 200 ] && [ "${frontend_code}" = 200 ] && [ "${proxy_code}" = 200 ]; then
        break
    fi
    if [ "${SECONDS}" -ge "${deadline}" ]; then
        detail="$(head -c 400 "${WORK_DIR}/health.json" 2>/dev/null || true)"
        fail "App not healthy within ${APP_HEALTH_TIMEOUT}s (backend=${backend_code}, frontend=${frontend_code}, proxy=${proxy_code}) ${detail}"
    fi
    log "Waiting for app health (backend=${backend_code}, frontend=${frontend_code}, proxy=${proxy_code})"
    sleep 10
done

SERVICES="$(remote 'cd ~/rag-e2e && sudo docker compose ps --format json' | jq -s '[.[] | {service: .Service, image: .Image, state: .State, health: .Health}]')"
DIGESTS="$(remote "sudo docker image inspect --format '{{index .RepoDigests 0}}' '${BACKEND_IMAGE}' '${FRONTEND_IMAGE}'" | jq -R . | jq -s .)"
MODELS="$(remote 'cd ~/rag-e2e && sudo docker compose exec -T backend python -c "
import json
from openai import OpenAI
from core.config import get_settings
from vectordbs.utils.embeddings import get_embeddings_for_vector_store
s = get_settings()
vector = get_embeddings_for_vector_store(\"model check\", s)[0]
client = OpenAI(base_url=s.openai_base_url, api_key=\"local-generation\", timeout=120)
reply = client.chat.completions.create(model=s.rag_llm, messages=[{\"role\": \"user\", \"content\": \"Reply with OK.\"}], max_tokens=8, temperature=0)
print(\"MODELS=\" + json.dumps({\"embedding_dim\": len(vector), \"generation_model\": reply.model, \"reply\": reply.choices[0].message.content}))
"' | sed -n 's/^MODELS=//p')" || fail "Local model check failed"
jq -e --arg llm "${GENERATION_MODEL}" --argjson dim "${EMBEDDING_DIM}" \
    '.embedding_dim == $dim and .generation_model == $llm and (.reply | length) > 0' <<< "${MODELS}" > /dev/null \
    || fail "Local model check returned unexpected output: ${MODELS}"
update_results --slurpfile health "${WORK_DIR}/health.json" --argjson services "${SERVICES}" \
    --argjson digests "${DIGESTS}" --arg llm "${GENERATION_MODEL}" --arg emb "${EMBEDDING_MODEL}" --argjson dim "${EMBEDDING_DIM}" \
    --argjson threads "${MODEL_THREADS}" \
    '.deployment = {status: "PASSED", backend_health: $health[0], frontend_status: 200, services: $services,
                    image_digests: $digests, generation_model: $llm, embedding_model: $emb, embedding_dim: $dim,
                    model_runtime: "llama.cpp b13735 (local CPU)", vcpus: $threads}'
if [ -n "$CANDIDATE_SHA" ]; then
    update_results '.deployment.candidate = (.metadata.candidate + {running_image_ids_verified:true})'
fi
step_done "health"

# -----------------------------------------------------------------------------
STAGE="browser-acceptance"
NODE_PATH="${PLAYWRIGHT_DIR}/node_modules" \
APP_URL="${APP_URL}" API_URL="${API_URL}" \
EVIDENCE_DIR="${EVIDENCE_DIR}" RESULTS_FILE="${RESULTS_FILE}" \
MANIFEST_FILE="${MANIFEST_FILE}" PDF_DIR="${WORK_DIR}/pdfs" \
CLOUD_PROVIDER="${CLOUD_PROVIDER}" RUN_ID="${RUN_ID}" INGESTION_TIMEOUT="${INGESTION_TIMEOUT}" \
    node "${SCRIPT_DIR}/capture-screenshots.mjs" < /dev/null || fail "Browser acceptance failed"
STEP_STARTED=${SECONDS}

# -----------------------------------------------------------------------------
STAGE="storage-verification"
log "Verifying Docling chunks, Milvus vectors, and citations"
jq -n --slurpfile m "${MANIFEST_FILE}" --slurpfile r "${RESULTS_FILE}" '{manifest: $m[0], results: $r[0]}' > "${WORK_DIR}/verify.json"
verify_code=0
remote_stdin 'cd ~/rag-e2e && sudo docker compose exec -T backend python /app/verify_storage.py' \
    < "${WORK_DIR}/verify.json" > "${WORK_DIR}/storage.json" 2> "${WORK_DIR}/storage.err" || verify_code=$?
jq -e . "${WORK_DIR}/storage.json" > /dev/null 2>&1 \
    || fail "Storage verification produced no result: $(tail -n 5 "${WORK_DIR}/storage.err" | tr '\n' ' ')"
update_results --slurpfile v "${WORK_DIR}/storage.json" '.storage_verification = $v[0]'
[ "${verify_code}" -eq 0 ] || fail "Storage verification failed: $(jq -r '.error // "unknown"' "${WORK_DIR}/storage.json")"
update_results --arg cloud "${CLOUD_PROVIDER}" '
    .ingestion_timing_rows = [
        .storage_verification.collections[] as $col
        | $col.files[]
        | select(.ingestion_timing != null)
        | .ingestion_timing + {cloud: $cloud, company: $col.company, filename: .filename}
    ]
' || fail "Could not build ingestion timing rows"
step_done "storage-verification"

# -----------------------------------------------------------------------------
STAGE="final-verification"
jq -e '
    (.collections | length) == 2
    and ([.collections[].files[]] | length) == 4
    and all(.collections[].files[]; .chunk_count > 0)
    and (.searches | length) == 4
    and all(.searches[]; .passed and (.citations | length) > 0 and .supporting_citation.filename == .filename
        and .screenshot and .citations_screenshot)
    and .storage_verification.status == "PASSED"
    and (.storage_verification.collections | length) == 2
    and ([.storage_verification.collections[].files[]] | length) == 4
    and all(.storage_verification.collections[].files[];
        .producer == "IBM Docling" and .docling_chunks > 0 and .docling_chunks == .milvus_vectors)
    and (.screenshots | length) >= 16
    and all(.steps[]; .status == "PASSED")
' "${RESULTS_FILE}" > /dev/null || fail "Acceptance evidence is incomplete"
while IFS= read -r shot; do
    [ -s "${EVIDENCE_DIR}/screenshots/${shot}" ] || fail "Screenshot ${shot} is missing"
done < <(jq -r '.screenshots[].file' "${RESULTS_FILE}")

step_done "final-verification"
update_results --arg at "$(now)" '.overall_status = "PASSED" | .metadata.completed_at = $at'
log "${CLOUD_PROVIDER} acceptance PASSED"
