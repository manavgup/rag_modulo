#!/usr/bin/env bash
# =============================================================================
# Prepare the cloud-e2e Nginx config from frontend/default.conf.
#
# Injects long proxy timeouts for HTTP RAG answers into location /api/ only.
# Leaves location /ws WebSocket timeouts (86400s) untouched — a global sed on
# every `proxy_pass http://backend:8000;` would duplicate those directives and
# make `nginx -t` fail (issue #872).
# =============================================================================
set -euo pipefail

INPUT="${1:?Usage: prepare-nginx-conf.sh <input-default.conf> <output-nginx.conf>}"
OUTPUT="${2:?Usage: prepare-nginx-conf.sh <input-default.conf> <output-nginx.conf>}"

if [[ ! -f "${INPUT}" ]]; then
  echo "error: input nginx config not found: ${INPUT}" >&2
  exit 1
fi

awk '
  /^[[:space:]]*location[[:space:]]+\/api\/[[:space:]]*\{/ {
    in_api = 1
  }
  in_api && /^[[:space:]]*proxy_pass[[:space:]]+http:\/\/backend:8000;/ && !injected {
    print
    print "        proxy_read_timeout 300s;"
    print "        proxy_send_timeout 300s;"
    injected = 1
    next
  }
  in_api && /^[[:space:]]*\}/ {
    in_api = 0
  }
  { print }
' "${INPUT}" > "${OUTPUT}"

grep -q 'proxy_read_timeout 300s' "${OUTPUT}" || {
  echo "error: failed to inject proxy_read_timeout 300s into location /api/" >&2
  exit 1
}
grep -q 'proxy_send_timeout 300s' "${OUTPUT}" || {
  echo "error: failed to inject proxy_send_timeout 300s into location /api/" >&2
  exit 1
}
