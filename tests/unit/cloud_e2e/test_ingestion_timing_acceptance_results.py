"""Acceptance-results.json carries ingestion timing rows from storage verification (#928)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_run_acceptance_builds_ingestion_timing_rows():
    """Mirror run-acceptance.sh jq after storage verification (no gate changes)."""
    acceptance = {
        "storage_verification": {
            "status": "PASSED",
            "collections": [
                {
                    "company": "IBM",
                    "files": [
                        {
                            "filename": "ibm-2024.pdf",
                            "ingestion_timing": {
                                "docling_convert_seconds": 1.0,
                                "chunking_seconds": 0.1,
                                "embedding_seconds": 0.5,
                                "vector_store_insert_seconds": 0.05,
                                "chunk_count": 10,
                            },
                        }
                    ],
                }
            ],
        }
    }
    tmp = Path("/tmp/acceptance-timing-test.json")
    tmp.write_text(json.dumps(acceptance), encoding="utf-8")
    result = subprocess.run(
        [
            "jq",
            "--arg",
            "cloud",
            "aws",
            """
            .ingestion_timing_rows = [
                .storage_verification.collections[] as $col
                | $col.files[]
                | select(.ingestion_timing != null)
                | .ingestion_timing + {cloud: $cloud, company: $col.company, filename: .filename}
            ]
            """,
            str(tmp),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    updated = json.loads(result.stdout)
    rows = updated["ingestion_timing_rows"]
    assert len(rows) == 1
    assert rows[0]["cloud"] == "aws"
    assert rows[0]["company"] == "IBM"
    assert rows[0]["filename"] == "ibm-2024.pdf"
    assert rows[0]["chunk_count"] == 10