"""Evidence locker renders per-file ingestion timing rows (#928)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
LOCKER_JS = ROOT / "cloud-e2e" / "scripts" / "generate-evidence-locker.js"


def test_evidence_locker_renders_ingestion_timing_table(tmp_path: Path) -> None:
    evidence_root = tmp_path / "evidence"
    aws_dir = evidence_root / "aws"
    azure_dir = evidence_root / "azure"
    aws_dir.mkdir(parents=True)
    azure_dir.mkdir(parents=True)

    timing_row = {
        "cloud": "aws",
        "company": "IBM",
        "filename": "ibm-2024.pdf",
        "page_count": 12,
        "chunk_count": 40,
        "docling_convert_seconds": 10.5,
        "chunking_seconds": 1.2,
        "embedding_seconds": 3.1,
        "vector_store_insert_seconds": 0.4,
        "total_seconds": 15.2,
        "embedding_request_count": 1,
        "embedding_request_count_batch_total": 3,
        "embedding_batch_size": 16,
    }
    acceptance = {
        "overall_status": "PASSED",
        "metadata": {"started_at": "2026-01-01T00:00:00Z", "completed_at": "2026-01-01T01:00:00Z"},
        "ingestion_timing_rows": [timing_row],
        "collections": [],
        "storage_verification": {"status": "PASSED", "collections": []},
        "steps": [],
    }
    (aws_dir / "acceptance-results.json").write_text(json.dumps(acceptance), encoding="utf-8")
    (aws_dir / "evidence.json").write_text(
        json.dumps({"metadata": {}, "acceptance": {"overall_status": "PASSED"}, "teardown": {"status": "verified_clean"}}),
        encoding="utf-8",
    )

    out = evidence_root / "evidence-locker.html"
    script = f"""
const {{ generateEvidenceLocker }} = require({json.dumps(str(LOCKER_JS))});
generateEvidenceLocker({{
  evidenceRoot: {json.dumps(str(evidence_root))},
  outputPath: {json.dumps(str(out))},
  awsStatus: "success",
  azureStatus: "skipped",
}});
"""
    subprocess.run(["node", "-e", script], check=True, cwd=ROOT)
    html = out.read_text(encoding="utf-8")
    assert "Per-file ingestion timing" in html
    assert "ibm-2024.pdf" in html
    assert "10.5" in html
    assert "is the per-file share of batch http requests" in html.lower()
    assert "is the batch total" in html.lower()