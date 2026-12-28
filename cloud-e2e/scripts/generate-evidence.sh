#!/usr/bin/env bash
set -euo pipefail

# Generate evidence JSON for a cloud provider
CLOUD_PROVIDER="${1:-${CLOUD_PROVIDER:-unknown}}"
RUN_ID="${RUN_ID:-unknown}"
GITHUB_SHA="${GITHUB_SHA:-unknown}"
ACCEPTANCE_STATUS="${ACCEPTANCE_STATUS:-unknown}"
EVIDENCE_DIR="evidence/${CLOUD_PROVIDER}"

mkdir -p "${EVIDENCE_DIR}"

# Get instance/VM info based on provider
if [ "${CLOUD_PROVIDER}" = "aws" ]; then
    INSTANCE_ID="${INSTANCE_ID:-unknown}"
    PUBLIC_IP="${PUBLIC_IP:-unknown}"
    RESOURCE_INFO=$(cat << EOF
{
  "instance_id": "${INSTANCE_ID}",
  "public_ip": "${PUBLIC_IP}",
  "region": "ca-central-1"
}
EOF
)
elif [ "${CLOUD_PROVIDER}" = "azure" ]; then
    VM_ID="${VM_ID:-unknown}"
    PUBLIC_IP="${PUBLIC_IP:-unknown}"
    RESOURCE_INFO=$(cat << EOF
{
  "vm_id": "${VM_ID}",
  "public_ip": "${PUBLIC_IP}",
  "location": "canadacentral"
}
EOF
)
else
    RESOURCE_INFO="{}"
fi

# Generate evidence JSON
cat > "${EVIDENCE_DIR}/evidence.json" << EOF
{
  "metadata": {
    "run_id": "${RUN_ID}",
    "github_sha": "${GITHUB_SHA}",
    "cloud_provider": "${CLOUD_PROVIDER}",
    "generated_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  },
  "provisioning": {
    "status": "completed",
    "resources": ${RESOURCE_INFO}
  },
  "acceptance": {
    "status": "${ACCEPTANCE_STATUS}",
    "tests_run": true
  },
  "teardown": {
    "status": "pending_verification"
  }
}
EOF

echo "Evidence JSON generated at ${EVIDENCE_DIR}/evidence.json"
