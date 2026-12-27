"""Verify exact complete publisher PDFs without modifying a single page or byte."""
import hashlib
import json
from pathlib import Path
import fitz

root=Path("/annual")
manifest=json.loads(Path("/proof/annual-report-provenance.json").read_text())
assert fitz.VersionBind==manifest["pymupdf"]
assert {m["company"] for m in manifest["documents"]}=={"ibm2025","rbc2025"}
for entry in manifest["documents"]:
    source=root/entry["full_filename"]
    assert source.stat().st_size==entry["full_bytes"]
    assert hashlib.sha256(source.read_bytes()).hexdigest()==entry["full_sha256"]
    with fitz.open(source) as original:
        assert len(original)==entry["full_pages"]
    print("PASS EXACT COMPLETE ORIGINAL SOURCE",json.dumps(entry),flush=True)
(root/"annual-proof-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
