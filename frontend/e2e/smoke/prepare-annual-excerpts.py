"""Create unchanged original-page excerpts with locked PyMuPDF, not synthetic text."""
import hashlib
import json
from pathlib import Path

import fitz

root = Path("/annual")
manifest = json.loads(Path("/proof/annual-report-provenance.json").read_text())
assert fitz.VersionBind == manifest["pymupdf"]
for entry in manifest["documents"]:
    source = root / f"{entry['company']}-2025-full.pdf"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == entry["full_sha256"]
    target = root / entry["excerpt_filename"]
    mapping = list(entry["physical_page_mapping"].values())
    assert mapping == list(range(mapping[0], mapping[-1] + 1))
    with fitz.open(source) as original, fitz.open() as excerpt:
        assert len(original) == entry["full_pages"]
        excerpt.insert_pdf(original, from_page=mapping[0] - 1, to_page=mapping[-1] - 1)
        excerpt.save(target, garbage=4, deflate=True, no_new_id=True)
        with fitz.open(target) as actual:
            assert len(actual) == entry["excerpt_pages"]
            assert all(actual[i].get_text() == original[mapping[i] - 1].get_text() for i in range(len(actual)))
    assert hashlib.sha256(target.read_bytes()).hexdigest() == entry["excerpt_sha256"]
    print("PASS SOURCE AND EXCERPT PROVENANCE", json.dumps(entry), flush=True)
