"""Acquire the exact publicly issued IBM report bytes verified against supplied file."""
import hashlib
import json
import os
from pathlib import Path
import subprocess

root = Path(os.environ["ATLAS_DOCLING_ASSETS"]) / "annual"
root.mkdir(parents=True, exist_ok=True)
url="https://www.ibm.com/downloads/documents/us-en/15db52348fc203a4"
target=root/"ibm-2025-full.pdf"
subprocess.run(["curl","--fail","--silent","--show-error","--location","--max-time","40",
                "--max-filesize","30000000",url,"-o",str(target)],check=True)
data=target.read_bytes()
sha=hashlib.sha256(data).hexdigest()
assert data.startswith(b"%PDF") and len(data)==3644305 and sha=="2d31534fce2e7cc0a462ebaac864677a465bf0491c9871cd862586e1b0543114"
print("PASS EXACT PUBLIC IBM PDF MATCH",json.dumps({"source_url":url,"sha256":sha,"bytes":len(data)}),flush=True)
