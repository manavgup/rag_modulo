"""Create exact unchanged original-page excerpts from both public annual report PDFs."""
import hashlib
import json
from pathlib import Path
import fitz

root=Path("/annual")
manifest=json.loads(Path("/proof/annual-report-provenance.json").read_text())
assert fitz.VersionBind==manifest["pymupdf"]
assert {m["company"] for m in manifest["documents"]}=={"ibm2025","rbc2025"}
digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for entry in manifest["documents"]:
    source=root/entry["full_filename"]
    assert digest(source)==entry["full_sha256"]
    mapping=list(entry["physical_page_mapping"].values())
    assert mapping==list(range(mapping[0],mapping[-1]+1))
    target=root/entry["excerpt_filename"]
    with fitz.open(source) as original,fitz.open() as excerpt:
        assert len(original)==entry["full_pages"]
        excerpt.insert_pdf(original,from_page=mapping[0]-1,to_page=mapping[-1]-1)
        excerpt.save(target,garbage=4,deflate=True,no_new_id=True)
        with fitz.open(target) as actual:
            assert len(actual)==entry["excerpt_pages"]
            assert all(actual[i].get_text()==original[mapping[i]-1].get_text() for i in range(len(actual)))
    assert digest(target)==entry["excerpt_sha256"]
    print("PASS EXACT ORIGINAL SOURCE AND EXCERPT",json.dumps(entry),flush=True)
(root/"annual-proof-manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
