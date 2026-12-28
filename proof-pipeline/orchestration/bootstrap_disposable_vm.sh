#!/usr/bin/env bash
# Future authorized NEW Ubuntu 24.04 disposable VM only.
# Requires root-approved 3h lease and exact cutoff. Does not touch cloud APIs.
set -euo pipefail
umask 077
: "${RAG_CLOUD_TEST_DEADLINE_EPOCH_MS:?absolute deadline}"
: "${HARNESS_DIR:?exact #856 checkout}"
: "${PRIVATE_TOOL_DIR:?new private absolute directory}"
[[ "$RAG_CLOUD_TEST_DEADLINE_EPOCH_MS" =~ ^[0-9]+$ ]]
case "${RAG_CLOUD_PROVIDER:?exact azure or aws label}" in azure) expected_user=ragrunner;; aws) expected_user=ubuntu;; *) exit 1;; esac
[[ $(id -un) == "$expected_user" && $(id -u) == 1000 ]]
[[ $(uname -m) == x86_64 ]]
. /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 ]]
: "${BUNDLE_DIR:?exact generated payload root}"
python3 "$BUNDLE_DIR/orchestration/guest_contract.py" harness "$HARNESS_DIR" >/dev/null
deadline_s=$((RAG_CLOUD_TEST_DEADLINE_EPOCH_MS/1000))
bounded() { local max=$1;shift;local n;n=$((deadline_s-$(date +%s)));(( n>60 )) || exit 1;(( n>max )) && n=$max; timeout --foreground "$n" "$@"; }
# Canonical Ubuntu signed package repositories; exact installed versions saved.
bounded 300 sudo apt-get update
bounded 600 sudo apt-get install -y --no-install-recommends docker.io docker-compose-v2 git curl ca-certificates python3 poppler-utils jq xz-utils
sudo systemctl enable --now docker
sudo usermod -aG docker "$expected_user"
version=$(sudo docker compose version --short)
python3 - "$version" <<'PY'
import re,sys
v=re.search(r"\d+\.\d+\.\d+",sys.argv[1]);assert v and tuple(map(int,v.group().split(".")))>=(2,24,4)
PY
sudo docker info --format '{{.ServerVersion}}'
# Actual official Node 24.24.0 release SHA256 verified from Node distribution
# metadata; no third party installer or mutable binary.
mkdir -m 700 "$PRIVATE_TOOL_DIR"
archive="$PRIVATE_TOOL_DIR/node-v24.24.0-linux-x64.tar.xz"
bounded 180 curl -fsSL --max-time 170 --output "$archive" https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.xz
printf 'e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17  %s\n' "$archive"|sha256sum -c -
tar -xJf "$archive" -C "$PRIVATE_TOOL_DIR"
export PATH="$PRIVATE_TOOL_DIR/node-v24.24.0-linux-x64/bin:$PATH"
[[ $(node --version) == v24.24.0 ]]
cd "$HARNESS_DIR/frontend"
before=$(sha256sum package-lock.json|cut -d' ' -f1)
bounded 600 npm ci
[[ $(sha256sum package-lock.json|cut -d' ' -f1) == "$before" ]]
bounded 600 npx playwright install --with-deps chromium
# Exact loopback-only ephemeral VM alias for genuine IdP, no public DNS.
python3 - <<'PY'
from pathlib import Path
p=Path("/etc/hosts")
for line in p.read_text().splitlines():
    toks=line.split("#")[0].split()
    if "idp.rag-proof.test" in toks[1:]:
        assert toks[0]=="127.0.0.1"
PY
if ! grep -qE '^127\.0\.0\.1[[:space:]]+idp\.rag-proof\.test([[:space:]]|$)' /etc/hosts; then
 printf '\n127.0.0.1 idp.rag-proof.test\n' | sudo tee -a /etc/hosts >/dev/null
fi
python3 - <<'PY'
import socket
assert {x[4][0] for x in socket.getaddrinfo("idp.rag-proof.test",8180,type=socket.SOCK_STREAM)}=={"127.0.0.1"}
PY
dpkg-query -W -f='${Package} ${Version}\n' docker.io docker-compose-v2 git curl python3 poppler-utils > "$PRIVATE_TOOL_DIR/os-tool-versions.txt"
echo 'Private VM runtime tooling verified. Reconnect the SSH session to activate disposable Docker group; app not started.'
