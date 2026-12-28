"""No static secret/source in EC2 user data, only reviewed worker and exact private payload hash."""
import base64,json,pathlib,hashlib
from guest_transport import validate
ROOT=pathlib.Path(__file__).parent
def render(c):
    validate(c)
    service="""[Unit]
Description=Exact private code-only RAG proof
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/ragproof-run
TimeoutStartSec=9000
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
"""
    runner="""#!/bin/bash
set -euo pipefail
umask 077
work=/home/ubuntu/rag-proof-code647
! systemctl is-active --quiet ssh.service
! systemctl is-active --quiet ssh.socket
install -d -m 0700 -o ubuntu -g ubuntu "$work"
timeout 300 apt-get update -qq
timeout 300 apt-get install -y --no-install-recommends git
for attempt in 1 2 3 4 5; do
 if runuser -u ubuntu -- python3 /usr/local/lib/ragproof/guest_transport.py fetch --config /etc/ragproof/config.json --work "$work"; then break; fi
 [[ ! -e "$work/payload.tar.gz" && "$attempt" != 5 ]] || exit 1
 sleep 15
done
runuser -u ubuntu -- bash "$work/source/run-guest-proof.sh" bootstrap "$work" /etc/ragproof/config.json
set +e
runuser -u ubuntu -- bash "$work/source/run-guest-proof.sh" acceptance "$work" /etc/ragproof/config.json
rc=$?
set -e
runuser -u ubuntu -- python3 /usr/local/lib/ragproof/guest_transport.py publish --config /etc/ragproof/config.json --work "$work"
exit "$rc"
"""
    expires=c['lease_end'].replace('T',' ')[:19]+' UTC'
    files={
      '/usr/local/lib/ragproof/guest_transport.py':('0644',(ROOT/'guest_transport.py').read_text()),
      '/etc/ragproof/config.json':('0644',json.dumps(c,sort_keys=True,separators=(',',':'))),
      '/usr/local/sbin/ragproof-run':('0755',runner),
      '/etc/systemd/system/ragproof-run.service':('0644',service),
      '/etc/systemd/system/ragproof-expiry.service':('0644','[Service]\nType=oneshot\nExecStart=/usr/bin/systemctl poweroff\n'),
      '/etc/systemd/system/ragproof-expiry.timer':('0644',f'[Timer]\nOnCalendar={expires}\nPersistent=true\nAccuracySec=1s\nUnit=ragproof-expiry.service\n[Install]\nWantedBy=timers.target\n')}
    data={'ssh_pwauth':False,'disable_root':True,'write_files':[{'path':p,'owner':'root:root','permissions':v[0],'content':v[1]} for p,v in files.items()],
          'runcmd':[['systemctl','daemon-reload'],['systemctl','enable','--now','ragproof-expiry.timer'],['systemctl','disable','--now','ssh.service','ssh.socket'],['systemctl','enable','--now','--no-block','ragproof-run.service']]}
    raw=('#cloud-config\n'+json.dumps(data,separators=(',',':'))).encode()
    if len(raw)>16*1024:raise ValueError('Raw EC2 user data exceeds 16 KiB')
    return base64.b64encode(raw).decode()
