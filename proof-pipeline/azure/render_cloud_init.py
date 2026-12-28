"""Generate non-secret cloud-init from exact reviewed script and public identifiers.
Private product/source is NOT embedded in custom_data or Terraform state.
"""
import argparse,base64,hashlib,json,pathlib
from guest_transport import validate

ROOT=pathlib.Path(__file__).resolve().parent

def data(config,script):
    validate(config)
    # JSON is valid YAML inside cloud-config; permissions by cloud-init.
    content={"write_files":[
      {"path":"/usr/local/lib/ragproof/guest_transport.py","owner":"root:root","permissions":"0644","content":script},
      {"path":"/etc/ragproof/config.json","owner":"root:root","permissions":"0644","content":json.dumps(config,sort_keys=True,separators=(',',':'))},
      {"path":"/usr/local/sbin/ragproof-run","owner":"root:root","permissions":"0755","content":'''#!/bin/bash
set -euo pipefail
umask 077
work=/home/ragrunner/rag-proof-code647
install -d -m 0700 -o ragrunner -g ragrunner "$work"
# Guest obtains only its own AAD storage identity, never runner/cloud credentials.
# Retry only before a verified payload exists, allowing bounded identity/network propagation.
for attempt in 1 2 3 4 5; do
  if runuser -u ragrunner -- python3 /usr/local/lib/ragproof/guest_transport.py fetch --config /etc/ragproof/config.json --work "$work"; then break; fi
  [[ ! -e "$work/payload.tar.gz" && "$attempt" != 5 ]] || exit 1
  sleep 15
done
# Immutable source payload has exact digest included in reviewed plan; app script runs unprivileged.
runuser -u ragrunner -- bash "$work/source/run-guest-proof.sh" bootstrap "$work" /etc/ragproof/config.json
set +e
runuser -u ragrunner -- bash "$work/source/run-guest-proof.sh" acceptance "$work" /etc/ragproof/config.json
rc=$?
set -e
runuser -u ragrunner -- python3 /usr/local/lib/ragproof/guest_transport.py publish --config /etc/ragproof/config.json --work "$work"
exit "$rc"
'''},
      {"path":"/etc/systemd/system/ragproof-run.service","owner":"root:root","permissions":"0644","content":'''[Unit]
Description=Exact one-shot private RAG proof
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ragproof-run
TimeoutStartSec=9000
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
'''}],"runcmd":[["systemctl","daemon-reload"],["systemctl","enable","--now","--no-block","ragproof-run.service"]]}
    raw=('#cloud-config\n'+json.dumps(content,separators=(',',':'))).encode()
    if len(raw)>64*1024:raise ValueError('Azure custom data size limit exceeded')
    return raw

def main():
    p=argparse.ArgumentParser();p.add_argument('--config',required=True);p.add_argument('--out',required=True);a=p.parse_args()
    raw=data(json.loads(pathlib.Path(a.config).read_text()),(ROOT/'guest_transport.py').read_text())
    pathlib.Path(a.out).write_text(base64.b64encode(raw).decode());print('Cloud-init SHA256:',hashlib.sha256(raw).hexdigest())
if __name__=='__main__':main()
