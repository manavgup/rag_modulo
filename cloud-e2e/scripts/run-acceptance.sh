#!/usr/bin/env bash
# =============================================================================
# RAG Modulo Cloud E2E Acceptance
# Deploys the app on the provisioned VM and runs full acceptance:
# collections -> PDF upload -> ingestion -> search/citations -> screenshots
# Fail-closed: DOCUMENT_VERIFICATION_ONLY is NOT a pass.
# =============================================================================
set -euo pipefail

error_handler() {
    local exit_code=$?
    local line_no=$1
    echo ""
    echo "!!! FATAL ERROR on line ${line_no}: exit code ${exit_code} !!!"
    write_failure_result "Script failed at line ${line_no} (exit ${exit_code})"
    exit "${exit_code}"
}
trap 'error_handler ${LINENO}' ERR

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
CLOUD_E2E_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

CLOUD_PROVIDER="${CLOUD_PROVIDER:-aws}"
RUN_ID="${RUN_ID:-unknown}"
GITHUB_SHA="${GITHUB_SHA:-unknown}"
EVIDENCE_DIR="${EVIDENCE_DIR:-evidence/${CLOUD_PROVIDER}}"

# Prefer VM_IP; fall back to INSTANCE_IP for older workflow env names
VM_IP="${VM_IP:-${INSTANCE_IP:-}}"
SSH_USER="${SSH_USER:-}"
SSH_KEY_FILE="${SSH_KEY_FILE:-}"

MANIFEST_FILE="${CLOUD_E2E_DIR}/annual-reports.json"
COMPOSE_FILE="${CLOUD_E2E_DIR}/docker-compose.yml"
MOCK_USER_ID="9bae4a21-718b-4c8b-bdd2-22857779a85b"
AUTH_HEADER="Authorization: Bearer dev-bypass-auth"

CLOUD_INIT_TIMEOUT="${CLOUD_INIT_TIMEOUT:-480}"
APP_HEALTH_TIMEOUT="${APP_HEALTH_TIMEOUT:-600}"
INGESTION_TIMEOUT="${INGESTION_TIMEOUT:-900}"

START_TIME="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

mkdir -p "${EVIDENCE_DIR}/screenshots" "${EVIDENCE_DIR}/logs" "${EVIDENCE_DIR}/searches" "${EVIDENCE_DIR}/pdfs"

write_failure_result() {
    local reason="$1"
    rm -rf "${EVIDENCE_DIR}/pdfs"
    cat > "${EVIDENCE_DIR}/acceptance-results.json" << EOF
{
  "metadata": {
    "run_id": "${RUN_ID}",
    "github_sha": "${GITHUB_SHA}",
    "cloud_provider": "${CLOUD_PROVIDER}",
    "vm_ip": "${VM_IP:-}",
    "started_at": "${START_TIME}",
    "completed_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  },
  "overall_status": "FAILED",
  "failure_reason": $(jq -Rn --arg r "${reason}" '$r'),
  "document_verification": {"status": "unknown"},
  "collections": {"status": "failed", "created": 0},
  "documents": {"status": "failed", "uploaded": 0},
  "search_tests": {"status": "failed", "completed": 0},
  "screenshots": {"status": "failed", "captured": 0},
  "notes": ["Full app deployment and acceptance is required. DOCUMENT_VERIFICATION_ONLY is not a pass."]
}
EOF
    cp "${EVIDENCE_DIR}/acceptance-results.json" "${EVIDENCE_DIR}/acceptance-result.json" 2>/dev/null || true
}

echo "=============================================================================="
echo "RAG Modulo Cloud E2E Acceptance"
echo "Provider : ${CLOUD_PROVIDER}"
echo "Run ID   : ${RUN_ID}"
echo "Commit   : ${GITHUB_SHA}"
echo "VM IP    : ${VM_IP:-NOT SET}"
echo "SSH User : ${SSH_USER:-NOT SET}"
echo "Evidence : ${EVIDENCE_DIR}"
echo "=============================================================================="

for cmd in jq curl sha256sum ssh scp; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "ERROR: Required command '${cmd}' not found"
        write_failure_result "Missing required command: ${cmd}"
        exit 1
    fi
done

if [[ -z "${VM_IP}" ]]; then
    write_failure_result "VM_IP/INSTANCE_IP not set"
    exit 1
fi
if [[ -z "${SSH_USER}" ]]; then
    write_failure_result "SSH_USER not set"
    exit 1
fi
if [[ -z "${SSH_KEY_FILE}" || ! -f "${SSH_KEY_FILE}" ]]; then
    write_failure_result "SSH_KEY_FILE missing or not found: ${SSH_KEY_FILE:-}"
    exit 1
fi
chmod 600 "${SSH_KEY_FILE}"

if [[ ! -f "${MANIFEST_FILE}" ]]; then
    write_failure_result "Manifest not found: ${MANIFEST_FILE}"
    exit 1
fi
if [[ ! -f "${COMPOSE_FILE}" ]]; then
    write_failure_result "Compose file not found: ${COMPOSE_FILE}"
    exit 1
fi

ssh_opts=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=30 -o ServerAliveInterval=15 -o ServerAliveCountMax=4 -i "${SSH_KEY_FILE}")

ssh_cmd() {
    ssh "${ssh_opts[@]}" "${SSH_USER}@${VM_IP}" "$@"
}

scp_to_vm() {
    scp "${ssh_opts[@]}" "$1" "${SSH_USER}@${VM_IP}:$2"
}

api() {
    # Call API through SSH on the VM (avoids exposing dependence on public routing alone)
    local method="$1"
    local path="$2"
    local data="${3:-}"
    if [[ -n "${data}" ]]; then
        ssh_cmd "curl -sfS -X ${method} 'http://127.0.0.1:8000${path}' -H '${AUTH_HEADER}' -H 'Content-Type: application/json' -d $(printf '%q' "${data}")"
    else
        ssh_cmd "curl -sfS -X ${method} 'http://127.0.0.1:8000${path}' -H '${AUTH_HEADER}' -H 'Content-Type: application/json'"
    fi
}

# -----------------------------------------------------------------------------
# Step 1: Wait for cloud-init / Docker
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 1: Waiting for cloud-init and Docker..."
cloud_init_start=$(date +%s)
ready=false
while (( $(date +%s) - cloud_init_start < CLOUD_INIT_TIMEOUT )); do
    if ssh_cmd 'test -f "$HOME/e2e/cloud-init-ready.json" && sudo docker --version && sudo docker compose version' >/dev/null 2>&1; then
        ready=true
        break
    fi
    echo "  waiting... ($(( $(date +%s) - cloud_init_start ))s)"
    sleep 15
done

ssh_cmd "sudo cat /var/log/cloud-init-output.log 2>/dev/null || true" > "${EVIDENCE_DIR}/logs/cloud-init-output.log" || true

if [[ "${ready}" != "true" ]]; then
    write_failure_result "Cloud-init/Docker not ready within ${CLOUD_INIT_TIMEOUT}s"
    exit 1
fi
ssh_cmd 'cat "$HOME/e2e/cloud-init-ready.json"' | tee "${EVIDENCE_DIR}/cloud-init-ready.json"
echo "  cloud-init ready"

# -----------------------------------------------------------------------------
# Step 2: Deploy RAG Modulo stack on the VM
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 2: Deploying RAG Modulo stack on VM..."
ssh_cmd 'mkdir -p "$HOME/rag-e2e/pdfs"'

# Transfer compose file
scp_to_vm "${COMPOSE_FILE}" "~/rag-e2e/docker-compose.yml"

# Write .env on the VM (LLM secrets from GitHub Actions env if present)
ssh_cmd 'cat > "$HOME/rag-e2e/.env"' << EOF
COLLECTIONDB_NAME=rag_modulo
COLLECTIONDB_USER=rag_modulo_user
COLLECTIONDB_PASS=rag_modulo_password
MINIO_ROOT_USER=minioadmin
MINIO_ROOT_PASSWORD=minioadmin
JWT_SECRET_KEY=e2e-cloud-jwt-secret-${RUN_ID}
BACKEND_IMAGE=${BACKEND_IMAGE:-ghcr.io/manavgup/rag_modulo/backend:latest}
FRONTEND_IMAGE=${FRONTEND_IMAGE:-ghcr.io/manavgup/rag_modulo/frontend:latest}
WATSONX_APIKEY=${WATSONX_APIKEY:-}
WATSONX_URL=${WATSONX_URL:-https://us-south.ml.cloud.ibm.com}
WATSONX_INSTANCE_ID=${WATSONX_INSTANCE_ID:-}
WATSONX_PROJECT_ID=${WATSONX_PROJECT_ID:-}
OPENAI_API_KEY=${OPENAI_API_KEY:-}
ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY:-}
RAG_LLM=${RAG_LLM:-ibm/granite-3-8b-instruct}
EOF

echo "  Pulling images and starting compose stack (this can take several minutes)..."
ssh_cmd 'cd "$HOME/rag-e2e" && sudo docker compose pull && sudo docker compose up -d' \
    | tee "${EVIDENCE_DIR}/logs/deploy.log"

# -----------------------------------------------------------------------------
# Step 3: Wait for backend + frontend health
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 3: Waiting for application health..."
app_start=$(date +%s)
backend_ok=false
frontend_ok=false

while (( $(date +%s) - app_start < APP_HEALTH_TIMEOUT )); do
    if ssh_cmd "curl -sfS http://127.0.0.1:8000/api/health >/dev/null" 2>/dev/null; then
        backend_ok=true
    fi
    if ssh_cmd "curl -sfS http://127.0.0.1:3000 >/dev/null" 2>/dev/null; then
        frontend_ok=true
    fi
    if [[ "${backend_ok}" == "true" && "${frontend_ok}" == "true" ]]; then
        break
    fi
    echo "  backend=${backend_ok} frontend=${frontend_ok} ($(( $(date +%s) - app_start ))s)"
    sleep 15
done

ssh_cmd 'cd "$HOME/rag-e2e" && sudo docker compose ps' > "${EVIDENCE_DIR}/logs/docker-ps.log" || true
ssh_cmd 'cd "$HOME/rag-e2e" && sudo docker compose logs --tail=200' > "${EVIDENCE_DIR}/logs/docker-logs.log" || true

if [[ "${backend_ok}" != "true" ]]; then
    write_failure_result "Backend health check failed within ${APP_HEALTH_TIMEOUT}s"
    exit 1
fi
if [[ "${frontend_ok}" != "true" ]]; then
    write_failure_result "Frontend health check failed within ${APP_HEALTH_TIMEOUT}s"
    exit 1
fi
echo "  backend and frontend healthy"

# -----------------------------------------------------------------------------
# Step 4: Download + verify annual reports
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 4: Downloading and verifying annual reports..."
jq empty "${MANIFEST_FILE}"
DOC_COUNT=$(jq '.documents | length' "${MANIFEST_FILE}")
if [[ "${DOC_COUNT}" != "4" ]]; then
    write_failure_result "Expected 4 documents in manifest, found ${DOC_COUNT}"
    exit 1
fi

VERIFIED_COUNT=0
VERIFIED_DOCS_FILE="${EVIDENCE_DIR}/verified-documents.jsonl"
: > "${VERIFIED_DOCS_FILE}"

while IFS= read -r row; do
    FILENAME=$(echo "$row" | jq -r '.filename')
    URL=$(echo "$row" | jq -r '.url')
    EXPECTED_SHA=$(echo "$row" | jq -r '.sha256')
    EXPECTED_BYTES=$(echo "$row" | jq -r '.bytes')
    COMPANY=$(echo "$row" | jq -r '.company')
    YEAR=$(echo "$row" | jq -r '.year')
    DEST="${EVIDENCE_DIR}/pdfs/${FILENAME}"

    echo "  Downloading ${FILENAME} (${COMPANY} ${YEAR})..."
    curl -fsSL --proto '=https' --max-time 180 --retry 3 -o "${DEST}" "${URL}"
    ACTUAL_BYTES=$(wc -c < "${DEST}" | tr -d ' ')
    ACTUAL_SHA=$(sha256sum "${DEST}" | awk '{print $1}')

    if [[ "${ACTUAL_SHA}" != "${EXPECTED_SHA}" ]]; then
        write_failure_result "SHA256 mismatch for ${FILENAME}"
        exit 1
    fi
    if [[ "${ACTUAL_BYTES}" != "${EXPECTED_BYTES}" ]]; then
        echo "  WARNING: byte size mismatch for ${FILENAME}: expected ${EXPECTED_BYTES}, got ${ACTUAL_BYTES}"
    fi

    echo "  ✓ ${FILENAME} verified"
    VERIFIED_COUNT=$((VERIFIED_COUNT + 1))
    echo "$row" | jq -c --argjson verified true '. + {verified: $verified}' >> "${VERIFIED_DOCS_FILE}"
    scp_to_vm "${DEST}" "~/rag-e2e/pdfs/${FILENAME}"
done < <(jq -c '.documents[]' "${MANIFEST_FILE}")

if [[ "${VERIFIED_COUNT}" -ne 4 ]]; then
    write_failure_result "Only verified ${VERIFIED_COUNT}/4 documents"
    exit 1
fi
echo "  All 4 documents verified and copied to VM"

# -----------------------------------------------------------------------------
# Step 5: Create IBM and RBC collections
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 5: Creating IBM and RBC collections..."

create_collection() {
    local name="$1"
    local payload
    payload=$(jq -nc --arg name "${name}" '{name: $name, is_private: false}')
    api POST "/api/collections" "${payload}"
}

IBM_RESP=$(create_collection "IBM Annual Reports")
RBC_RESP=$(create_collection "RBC Annual Reports")
echo "${IBM_RESP}" | tee "${EVIDENCE_DIR}/ibm-collection.json" >/dev/null
echo "${RBC_RESP}" | tee "${EVIDENCE_DIR}/rbc-collection.json" >/dev/null

IBM_COLLECTION_ID=$(echo "${IBM_RESP}" | jq -r '.id // empty')
RBC_COLLECTION_ID=$(echo "${RBC_RESP}" | jq -r '.id // empty')

if [[ -z "${IBM_COLLECTION_ID}" || -z "${RBC_COLLECTION_ID}" ]]; then
    write_failure_result "Failed to create IBM/RBC collections"
    exit 1
fi
echo "  IBM collection: ${IBM_COLLECTION_ID}"
echo "  RBC collection: ${RBC_COLLECTION_ID}"
COLLECTIONS_CREATED=2

# -----------------------------------------------------------------------------
# Step 6: Upload 2024 + 2025 PDFs to each collection
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 6: Uploading annual reports..."

upload_pdf() {
    local collection_id="$1"
    local filename="$2"
    ssh_cmd "curl -sfS -X POST 'http://127.0.0.1:8000/api/collections/${collection_id}/documents' \
        -H '${AUTH_HEADER}' \
        -F \"files=@\${HOME}/rag-e2e/pdfs/${filename}\""
}

DOCUMENTS_UPLOADED=0
for year in 2024 2025; do
    resp=$(upload_pdf "${IBM_COLLECTION_ID}" "ibm-${year}-full.pdf")
    echo "${resp}" > "${EVIDENCE_DIR}/upload-ibm-${year}.json"
    echo "  ✓ uploaded ibm-${year}-full.pdf"
    DOCUMENTS_UPLOADED=$((DOCUMENTS_UPLOADED + 1))
done
for year in 2024 2025; do
    resp=$(upload_pdf "${RBC_COLLECTION_ID}" "rbc-${year}-full.pdf")
    echo "${resp}" > "${EVIDENCE_DIR}/upload-rbc-${year}.json"
    echo "  ✓ uploaded rbc-${year}-full.pdf"
    DOCUMENTS_UPLOADED=$((DOCUMENTS_UPLOADED + 1))
done

if [[ "${DOCUMENTS_UPLOADED}" -ne 4 ]]; then
    write_failure_result "Uploaded ${DOCUMENTS_UPLOADED}/4 documents"
    exit 1
fi

# -----------------------------------------------------------------------------
# Step 7: Wait for ingestion / indexing
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 7: Waiting for document ingestion..."

collection_ready() {
    local collection_id="$1"
    local expected_files="$2"
    local info
    info=$(api GET "/api/collections/${collection_id}" || true)
    if [[ -z "${info}" ]]; then
        return 1
    fi
    echo "${info}" > "${EVIDENCE_DIR}/collection-${collection_id}.json"
    local status file_count chunked
    status=$(echo "${info}" | jq -r '.status // empty')
    file_count=$(echo "${info}" | jq '.files | length // 0')
    chunked=$(echo "${info}" | jq '[.files[]? | select((.chunk_count // 0) > 0)] | length')
    echo "  collection ${collection_id}: status=${status} files=${file_count} chunked=${chunked}"
    [[ "${file_count}" -ge "${expected_files}" && "${chunked}" -ge "${expected_files}" ]]
}

ingest_start=$(date +%s)
ibm_ready=false
rbc_ready=false
while (( $(date +%s) - ingest_start < INGESTION_TIMEOUT )); do
    if collection_ready "${IBM_COLLECTION_ID}" 2; then ibm_ready=true; fi
    if collection_ready "${RBC_COLLECTION_ID}" 2; then rbc_ready=true; fi
    if [[ "${ibm_ready}" == "true" && "${rbc_ready}" == "true" ]]; then
        break
    fi
    sleep 20
done

if [[ "${ibm_ready}" != "true" || "${rbc_ready}" != "true" ]]; then
    write_failure_result "Document ingestion did not complete (ibm=${ibm_ready}, rbc=${rbc_ready})"
    exit 1
fi
echo "  ingestion complete for IBM and RBC"

# -----------------------------------------------------------------------------
# Step 8: Real search / RAG queries with citation checks
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 8: Running search/RAG queries..."

SEARCHES_COMPLETED=0
SEARCH_RESULTS_FILE="${EVIDENCE_DIR}/search-summary.json"
echo '[]' > "${SEARCH_RESULTS_FILE}"

run_search() {
    local company="$1"
    local year="$2"
    local collection_id="$3"
    local query="$4"
    local expected_amount="$5"

    local payload
    payload=$(jq -nc \
        --arg q "${query}" \
        --arg cid "${collection_id}" \
        --arg uid "${MOCK_USER_ID}" \
        '{question: $q, collection_id: $cid, user_id: $uid}')

    echo "  Searching (${company} ${year}): ${query}"
    local response
    if ! response=$(api POST "/api/search" "${payload}"); then
        echo "  ✗ search request failed for ${company} ${year}"
        return 1
    fi

    local out="${EVIDENCE_DIR}/searches/${company}-${year}.json"
    echo "${response}" | tee "${out}" >/dev/null

    local answer docs_count
    answer=$(echo "${response}" | jq -r '.answer // empty')
    docs_count=$(echo "${response}" | jq '.documents | length // 0')
    local has_citations
    has_citations=$(echo "${response}" | jq '(.query_results | length // 0) > 0 or (.documents | length // 0) > 0 or (.structured_answer != null)')

    if [[ -z "${answer}" ]]; then
        echo "  ✗ empty answer for ${company} ${year}"
        return 1
    fi

    # Normalize amount match: allow 16240 or 16,240 or 16.240
    local amount_plain
    amount_plain=$(echo "${expected_amount}" | tr -d ',')
    if ! echo "${answer}" | grep -Eq "${expected_amount}|${amount_plain}"; then
        echo "  ✗ answer missing expected amount ${expected_amount}"
        echo "    answer excerpt: $(echo "${answer}" | head -c 300)"
        return 1
    fi
    if [[ "${has_citations}" != "true" ]]; then
        echo "  ✗ no citations/documents returned for ${company} ${year}"
        return 1
    fi

    echo "  ✓ ${company} ${year}: answer+citations ok (docs=${docs_count})"
    jq --arg company "${company}" --arg year "${year}" --arg query "${query}" \
        --arg amount "${expected_amount}" --arg answer "${answer}" --argjson docs "${docs_count}" \
        '. + [{company: $company, year: ($year|tonumber), query: $query, expected_amount: $amount, answer: $answer, documents: $docs, passed: true}]' \
        "${SEARCH_RESULTS_FILE}" > "${SEARCH_RESULTS_FILE}.tmp"
    mv "${SEARCH_RESULTS_FILE}.tmp" "${SEARCH_RESULTS_FILE}"
    SEARCHES_COMPLETED=$((SEARCHES_COMPLETED + 1))
    return 0
}

# One query per company/year using manifest facts
while IFS= read -r row; do
    company=$(echo "$row" | jq -r '.company')
    year=$(echo "$row" | jq -r '.year')
    query=$(echo "$row" | jq -r '.fact.query')
    amount=$(echo "$row" | jq -r '.fact.amount')
    if [[ "${company}" == "IBM" ]]; then
        cid="${IBM_COLLECTION_ID}"
    else
        cid="${RBC_COLLECTION_ID}"
    fi
    run_search "${company}" "${year}" "${cid}" "${query}" "${amount}"
done < <(jq -c '.documents[]' "${MANIFEST_FILE}")

if [[ "${SEARCHES_COMPLETED}" -lt 4 ]]; then
    write_failure_result "Only ${SEARCHES_COMPLETED}/4 search queries passed with citations"
    exit 1
fi

# -----------------------------------------------------------------------------
# Step 9: Capture browser screenshots
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 9: Capturing screenshots..."

# SSH tunnels for frontend/backend to local Playwright
ssh -f -N -L 13000:127.0.0.1:3000 -L 18000:127.0.0.1:8000 "${ssh_opts[@]}" "${SSH_USER}@${VM_IP}" || true
TUNNEL_PIDS=$(pgrep -f "ssh .*13000:127.0.0.1:3000" || true)

cleanup_tunnels() {
    if [[ -n "${TUNNEL_PIDS:-}" ]]; then
        kill ${TUNNEL_PIDS} 2>/dev/null || true
    fi
}
trap 'cleanup_tunnels' EXIT

# Give tunnel a moment
sleep 3

export APP_BASE_URL="http://127.0.0.1:13000"
export SCREENSHOTS_DIR="${EVIDENCE_DIR}/screenshots"
export AUTH_TOKEN="dev-bypass-auth"

SCREENSHOTS_CAPTURED=0
if command -v npx >/dev/null 2>&1; then
    # Ensure playwright is available (workflow installs it, but be resilient)
    npm install --no-save playwright >/dev/null 2>&1 || true
    npx playwright install chromium >/dev/null 2>&1 || true
    if node "${SCRIPT_DIR}/capture-screenshots.mjs"; then
        SCREENSHOTS_CAPTURED=$(find "${EVIDENCE_DIR}/screenshots" -type f -name '*.png' | wc -l | tr -d ' ')
    fi
fi

if [[ "${SCREENSHOTS_CAPTURED}" -lt 1 ]]; then
    write_failure_result "No screenshots captured"
    exit 1
fi
echo "  captured ${SCREENSHOTS_CAPTURED} screenshots"

# -----------------------------------------------------------------------------
# Step 10: Write pass evidence (fail-closed otherwise)
# -----------------------------------------------------------------------------
echo ""
echo ">>> Step 10: Writing acceptance results..."

VERIFIED_DOCS_JSON=$(jq -s '.' "${VERIFIED_DOCS_FILE}")
SEARCH_SUMMARY=$(cat "${SEARCH_RESULTS_FILE}")

cat > "${EVIDENCE_DIR}/acceptance-results.json" << EOF
{
  "metadata": {
    "run_id": "${RUN_ID}",
    "github_sha": "${GITHUB_SHA}",
    "cloud_provider": "${CLOUD_PROVIDER}",
    "vm_ip": "${VM_IP}",
    "started_at": "${START_TIME}",
    "completed_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  },
  "overall_status": "PASSED",
  "document_verification": {
    "status": "passed",
    "total_documents": 4,
    "verified_documents": ${VERIFIED_COUNT},
    "documents": ${VERIFIED_DOCS_JSON}
  },
  "collections": {
    "status": "passed",
    "created": ${COLLECTIONS_CREATED},
    "ibm_collection_id": "${IBM_COLLECTION_ID}",
    "rbc_collection_id": "${RBC_COLLECTION_ID}"
  },
  "documents": {
    "status": "passed",
    "uploaded": ${DOCUMENTS_UPLOADED}
  },
  "search_tests": {
    "status": "passed",
    "completed": ${SEARCHES_COMPLETED},
    "results": ${SEARCH_SUMMARY}
  },
  "screenshots": {
    "status": "passed",
    "captured": ${SCREENSHOTS_CAPTURED}
  },
  "notes": [
    "Full app deployment completed on ${CLOUD_PROVIDER}",
    "IBM and RBC collections created with 2024+2025 annual reports",
    "Search queries returned answers with citations",
    "Browser screenshots captured for evidence locker"
  ]
}
EOF

# Keep a copy under the name generate-evidence-locker looks for
cp "${EVIDENCE_DIR}/acceptance-results.json" "${EVIDENCE_DIR}/acceptance-result.json" 2>/dev/null || true

# Never upload publisher PDF bytes as CI artifacts
rm -rf "${EVIDENCE_DIR}/pdfs"

echo ""
echo "=============================================================================="
echo "ACCEPTANCE PASSED"
echo "Collections : ${COLLECTIONS_CREATED}/2"
echo "Documents   : ${DOCUMENTS_UPLOADED}/4"
echo "Searches    : ${SEARCHES_COMPLETED}/4"
echo "Screenshots : ${SCREENSHOTS_CAPTURED}"
echo "=============================================================================="

cleanup_tunnels
trap - EXIT ERR
exit 0
