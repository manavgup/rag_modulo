"""Offline negative controls for the independent live storage verifier."""
from __future__ import annotations

import copy
import importlib.util
import json
import unittest
from pathlib import Path
from typing import Any
from uuid import uuid4

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("verify_stored_reports", HERE / "verify-stored-reports.py")
assert SPEC and SPEC.loader
VERIFIER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VERIFIER)
MANIFEST = json.loads((HERE / "annual-reports.json").read_text())


def synthetic_browser_contract() -> dict[str, Any]:
    """Only synthetic evidence structure; no cloud runtime or actual result claimed."""
    proof = {
        "provider": "aws",
        "product_sha": "1" * 40,
        "status": "BROWSER_PASS_STORAGE_VERIFICATION_REQUIRED",
        "documents": copy.deepcopy(MANIFEST["documents"]),
        "auth": {"real_userinfo_status": 200, "negative_http_statuses": [401, 403, 401, 401], "user_id": str(uuid4())},
        "collections": [],
    }
    for company in ("IBM", "RBC"):
        cid = str(uuid4())
        row = {"company": company, "id": cid, "name": f"{company} test", "vector_db_name": company, "upload_http_status": 200, "uploads": [], "api_files": [], "ui_files": [], "queries": []}
        for d in (f for f in MANIFEST["documents"] if f["company"] == company):
            did = str(uuid4())
            row["uploads"].append({"filename": d["filename"], "collection_id": cid, "document_id": did, "file_size_bytes": d["bytes"]})
            file = {"filename": d["filename"], "document_id": did, "bytes": d["bytes"], "chunk_count": 21}
            row["api_files"].append(file)
            row["ui_files"].append(copy.deepcopy(file))
            amount = d["fact"]["amount"]
            row["queries"].append({"filename": d["filename"], "http": 201, "answer": amount, "browser_assertions": "PASS", "citations": [{"document_id": did, "chunk_id": "abc", "page_number": d["fact"]["pages"][0], "excerpt": amount}]})
        row["queries"].append({"filename": "cross-collection", "http": 201, "answer": "Cannot determine", "browser_assertions": "PASS", "citations": []})
        proof["collections"].append(row)
    return proof


class ContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.proof = synthetic_browser_contract()

    def test_correct_offline_contract(self) -> None:
        self.assertEqual(len(VERIFIER.validate_input(MANIFEST, self.proof)), 4)

    def test_browser_failure_cannot_pass_storage(self) -> None:
        self.proof["status"] = "FAIL"
        with self.assertRaisesRegex(ValueError, "browser acceptance"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_wrong_manifest_rejected(self) -> None:
        self.proof["documents"][0]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "manifest"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_auth_false_green_rejected(self) -> None:
        self.proof["auth"]["negative_http_statuses"][0] = 200
        with self.assertRaisesRegex(ValueError, "Authentication controls"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_shared_vector_collection_rejected(self) -> None:
        self.proof["collections"][1]["vector_db_name"] = self.proof["collections"][0]["vector_db_name"]
        with self.assertRaisesRegex(ValueError, "Shared collection"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_source_bytestream_count_must_match(self) -> None:
        self.proof["collections"][0]["uploads"][0]["file_size_bytes"] = 42
        with self.assertRaisesRegex(ValueError, "Upload source"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_zero_and_false_green_chunks_rejected(self) -> None:
        for count in (0, 1, 2, 21.0, True):
            with self.subTest(count=count):
                copy_proof = copy.deepcopy(self.proof)
                copy_proof["collections"][0]["api_files"][0]["chunk_count"] = count
                with self.assertRaisesRegex(ValueError, "chunk counts"):
                    VERIFIER.validate_input(MANIFEST, copy_proof)

    def test_wrong_doc_and_year_citation_rejected(self) -> None:
        self.proof["collections"][0]["queries"][0]["citations"][0]["document_id"] = self.proof["collections"][0]["uploads"][1]["document_id"]
        with self.assertRaisesRegex(ValueError, "target-year"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_foreign_collection_citation_rejected(self) -> None:
        self.proof["collections"][0]["queries"][0]["citations"][0]["document_id"] = self.proof["collections"][1]["uploads"][0]["document_id"]
        with self.assertRaisesRegex(ValueError, "Cross-collection"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_missing_year_query_rejected(self) -> None:
        self.proof["collections"][0]["queries"].pop()
        with self.assertRaisesRegex(ValueError, "Missing year-specific"):
            VERIFIER.validate_input(MANIFEST, self.proof)

    def test_exact_quote_and_page_binding(self) -> None:
        c = {"document_id": "doc", "chunk_id": "chunk", "page_number": 12, "excerpt": "Known\n fact 100"}
        row = {"document_id": "doc", "chunk_id": "chunk", "page_number": 12, "text": "Known fact 100 indeed"}
        VERIFIER.validate_citation(c, row, "This Known fact 100 is present.")
        for key, value in (("document_id", "other"), ("chunk_id", "other"), ("page_number", 11), ("excerpt", "Invented quote")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                VERIFIER.validate_citation({**c, key: value}, row, "Known fact 100")
        with self.assertRaisesRegex(ValueError, "original physical page"):
            VERIFIER.validate_citation(c, row, "A different physical page")

    def test_vector_actual_dimensions_finite_and_nonzero(self) -> None:
        VERIFIER.validate_vector([1.0] + [0.0] * 1023)
        for vector in ([0] * 1024, [1] * 384, [float("nan")] * 1024, [float("inf")] * 1024):
            with self.subTest(length=len(vector)), self.assertRaises(ValueError):
                VERIFIER.validate_vector(vector)


if __name__ == "__main__":
    unittest.main(verbosity=2)
