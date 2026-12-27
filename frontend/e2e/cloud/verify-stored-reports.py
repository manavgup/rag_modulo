"""Read-only independent storage/citation acceptance in the actual private backend.

Run inside the reviewed backend container, with the pinned manifest supplied as
argv[1] and the private browser-results JSON on stdin. No provider login, model
inference, resource change, or synthetic evidence. Only summary metadata emitted.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any
from uuid import UUID


class AcceptanceError(ValueError):
    """A safe, deliberate acceptance assertion."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AcceptanceError(message)


def normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def validate_citation(citation: dict[str, Any], row: dict[str, Any], page_text: str) -> None:
    """Exact normalized excerpt must occur in both stored chunk and original physical page."""
    require(citation["document_id"] == row["document_id"], "Citation document binding mismatch")
    require(citation["chunk_id"] == row["chunk_id"], "Citation chunk binding mismatch")
    require(citation["page_number"] == row["page_number"], "Citation physical page binding mismatch")
    excerpt = normalize(citation["excerpt"])
    require(bool(excerpt) and excerpt in normalize(row["text"]), "Citation is not an actual stored quote")
    require(excerpt in normalize(page_text), "Citation quote is not on the specified original physical page")


def validate_vector(vector: Any, dim: int = 1024) -> None:
    require(len(vector) == dim, "Stored vector dimensions mismatch")
    require(all(math.isfinite(float(x)) for x in vector), "Stored vector contains non-finite value")
    require(any(float(x) != 0 for x in vector), "Stored vector is all zero")


def validate_input(manifest: dict[str, Any], proof: dict[str, Any]) -> dict[str, dict[str, Any]]:
    require(proof["status"] == "BROWSER_PASS_STORAGE_VERIFICATION_REQUIRED", "Actual browser acceptance did not pass")
    require(proof["provider"] in {"aws", "azure"}, "Expected approved provider label")
    require(re.fullmatch(r"[0-9a-f]{40}", proof["product_sha"]) is not None, "Missing immutable product SHA")
    require(proof["documents"] == manifest["documents"], "Browser manifest does not match reviewed source manifest")
    docs = {d["filename"]: d for d in manifest["documents"]}
    require(len(docs) == 4, "Exactly four distinct full reports required")
    require({(d["company"], d["year"]) for d in docs.values()} == {("RBC", 2024), ("RBC", 2025), ("IBM", 2024), ("IBM", 2025)}, "Wrong company/year matrix")
    auth = proof["auth"]
    require(auth["real_userinfo_status"] == 200 and len(auth["negative_http_statuses"]) == 4 and all(s in {401, 403} for s in auth["negative_http_statuses"]), "Authentication controls incomplete")
    UUID(auth["user_id"])
    records = proof["collections"]
    require(len(records) == 2 and {r["company"] for r in records} == {"IBM", "RBC"}, "Two distinct company collections required")
    require(len({r["id"] for r in records}) == 2 and len({r["vector_db_name"] for r in records}) == 2, "Shared collection identity")
    require(len({f["document_id"] for r in records for f in r["uploads"]}) == 4, "Distinct source document identities required")
    for record in records:
        UUID(record["id"])
        expected = {name for name, d in docs.items() if d["company"] == record["company"]}
        require(record["upload_http_status"] == 200 and len(record["uploads"]) == 2 and {f["filename"] for f in record["uploads"]} == expected, "Full document upload evidence mismatch")
        uploads = {f["filename"]: f for f in record["uploads"]}
        for f in uploads.values():
            UUID(f["document_id"])
            require(f["collection_id"] == record["id"] and f["file_size_bytes"] == docs[f["filename"]]["bytes"], "Upload source binding mismatch")
        counts = record["api_files"]
        ui = record["ui_files"]
        require(len(counts) == len(ui) == 2 and {f["filename"] for f in counts} == {f["filename"] for f in ui} == expected, "Incomplete per-file UI/API counts")
        by_ui = {f["filename"]: f for f in ui}
        for f in counts:
            u = by_ui[f["filename"]]
            require(type(f["chunk_count"]) is int and f["chunk_count"] > 1 and f["chunk_count"] == u["chunk_count"], "Missing or mismatched real UI/API chunk counts")
            require(f["document_id"] == u["document_id"] == uploads[f["filename"]]["document_id"] and f["bytes"] == docs[f["filename"]]["bytes"], "UI/API document binding mismatch")
        require(len(record["queries"]) == 3 and {q["filename"] for q in record["queries"]} == expected | {"cross-collection"}, "Missing year-specific/cross-collection queries")
        require(all(q["http"] in {200, 201} and q["browser_assertions"] == "PASS" for q in record["queries"]), "Browser query assertions incomplete")
        for q in record["queries"]:
            ids = {f["document_id"] for f in uploads.values()}
            require(all(c["document_id"] in ids for c in q["citations"]), "Cross-collection citation")
            if q["filename"] in expected:
                d = docs[q["filename"]]
                amount = d["fact"]["amount"]
                require(amount in q["answer"] or amount.replace(",", "") in q["answer"], "Wrong known-answer amount")
                require(any(c["document_id"] == uploads[q["filename"]]["document_id"] and c["page_number"] in d["fact"]["pages"] and (amount in c["excerpt"] or amount.replace(",", "") in c["excerpt"]) for c in q["citations"]), "Missing target-year physical source citation")
    return docs


def inspect(manifest: dict[str, Any], proof: dict[str, Any]) -> dict[str, Any]:
    docs = validate_input(manifest, proof)
    # Import actual application services only during the live verification, so
    # offline verifier tests never connect to PostgreSQL or Milvus.
    logging.disable(logging.CRITICAL)
    import fitz
    from core.config import get_settings
    from pymilvus import Collection as MilvusCollection, connections
    from rag_solution.file_management.database import SessionLocal, engine
    from rag_solution.models import Collection
    from rag_solution.models.llm_model import LLMModel
    from rag_solution.models.llm_provider import LLMProvider
    from sqlalchemy import select, text

    settings = get_settings()
    require(not (settings.testing or settings.skip_auth or settings.development_mode), "Real private application authentication required")
    require(os.environ.get("E2E_MODE", "false") == "false" and os.environ.get("RAG_SMOKE_FIXTURE", "0") == "0", "No mock fixture runtime allowed")
    require(settings.collectiondb_host == "postgres" and settings.milvus_host == "milvus-standalone", "Expected private staging Compose service names")
    require(settings.vector_db == "milvus" and settings.embedding_dim == 1024 and settings.embedding_provider == "openai-compatible" and settings.embedding_model == "Qwen/Qwen3-Embedding-0.6B" and settings.embedding_base_url == "http://embedding-server:8080/v1", "Expected actual private Qwen/Milvus configuration")
    require(settings.enable_docling and settings.use_docling_chunker and not settings.docling_fallback_enabled, "Expected actual Docling processing; no fallback")
    require(not (settings.wx_api_key or settings.openai_api_key or settings.anthropic_api_key), "Unexpected external model provider credentials")
    engine.echo = False
    expected_user = UUID(proof["auth"]["user_id"])
    summary: dict[str, Any] = {"status": "STORAGE_AND_CITATION_PASS_TEARDOWN_REQUIRED", "provider": proof["provider"], "product_sha": proof["product_sha"], "collections": []}
    # No database writes: explicitly set PostgreSQL transaction read-only.
    with SessionLocal() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        providers = db.scalars(select(LLMProvider).where(LLMProvider.is_active.is_(True))).all()
        require(len(providers) == 1 and providers[0].is_default and providers[0].name == "openai" and providers[0].base_url == "http://generation-server.rag-staging.test:8081/v1", "No verified local generation provider configuration")
        models = db.scalars(select(LLMModel).where(LLMModel.provider_id == providers[0].id, LLMModel.is_default.is_(True), LLMModel.is_active.is_(True))).all()
        require(any(m.model_id == "Qwen/Qwen3-1.7B" and m.default_model_id == "Qwen/Qwen3-1.7B" and m.model_type.value.lower() == "generation" for m in models), "Expected exact local Qwen generation model")
        connections.connect(alias="cloud_acceptance_readonly",host=settings.milvus_host,port=settings.milvus_port)
        try:
            for record in proof["collections"]:
                collection = db.get(Collection,UUID(record["id"]))
                require(collection is not None and collection.name == record["name"] and collection.is_private and collection.vector_db_name == record["vector_db_name"], "Actual relational collection binding mismatch")
                require(collection.status.value.lower() in {"ready","completed"} and {u.user_id for u in collection.users} == {expected_user}, "Collection readiness or private owner mismatch")
                by_name = {f["filename"]: f for f in record["api_files"]}
                require({f.filename for f in collection.files} == set(by_name), "Actual relational collection files mismatch")
                by_id = {}
                pdfs = {}
                try:
                    for f in collection.files:
                        uid = str(f.document_id)
                        meta = docs[f.filename]
                        require(f.user_id == expected_user and uid == by_name[f.filename]["document_id"], "Actual relational file identity mismatch")
                        p = Path(f.file_path).resolve()
                        require(p.is_relative_to(Path("/data")) and p.name == f.filename and p.stat().st_size == meta["bytes"], "Uploaded bytes not in expected private storage")
                        with p.open("rb") as stream:
                            require(hashlib.file_digest(stream,"sha256").hexdigest() == meta["sha256"], "Persisted upload SHA256 mismatch")
                        pdf = fitz.open(p)
                        pdfs[uid] = pdf
                        require(len(pdf) == meta["pages"], "Persisted full original physical page count mismatch")
                        by_id[uid] = {"meta":meta,"expected_count":by_name[f.filename]["chunk_count"]}
                    citations = [c for q in record["queries"] for c in q["citations"]]
                    citation_keys = {(c["document_id"],c["chunk_id"]) for c in citations}
                    seen_citations = set()
                    seen_chunks = set()
                    counts: Counter = Counter()
                    vectors = MilvusCollection(name=collection.vector_db_name,using="cloud_acceptance_readonly")
                    dimension = next(f.params["dim"] for f in vectors.schema.fields if f.name == settings.embedding_field)
                    require(dimension == 1024, "Actual Milvus schema dimension mismatch")
                    # Uncapped iterator over every row, not a top-k search or
                    # approximate num_entities; detect foreign/unattributed rows.
                    iterator = vectors.query_iterator(batch_size=64,expr="",output_fields=["document_id","text","page_number","chunk_id",settings.embedding_field],consistency_level="Strong")
                    try:
                        while batch := iterator.next():
                            for row in batch:
                                uid = row["document_id"]
                                require(uid in by_id, "Unexpected document in actual vector collection")
                                key = (uid,row["chunk_id"])
                                require(bool(row["chunk_id"]) and key not in seen_chunks and bool(row["text"].strip()), "Duplicate or empty actual stored chunk")
                                seen_chunks.add(key); counts[uid] += 1
                                validate_vector(row[settings.embedding_field])
                                if key in citation_keys:
                                    for c in (c for c in citations if (c["document_id"],c["chunk_id"]) == key):
                                        page = c["page_number"]
                                        require(type(page) is int and 1 <= page <= len(pdfs[uid]), "Invalid original physical citation page")
                                        validate_citation(c,row,pdfs[uid][page-1].get_text(sort=True))
                                    seen_citations.add(key)
                    finally:
                        iterator.close()
                    require(seen_citations == citation_keys, "Actual cited chunks not present in storage")
                    files = []
                    for uid, source in by_id.items():
                        require(counts[uid] == source["expected_count"] and counts[uid] > 1, "Actual stored vectors disagree with UI/API count")
                        files.append({"filename":source["meta"]["filename"],"sha256":source["meta"]["sha256"],"stored_vectors":counts[uid],"api_ui_count":source["expected_count"],"dimensions":dimension})
                    summary["collections"].append({"company":record["company"],"files":files,"validated_citations":len(citations),"queries":len(record["queries"])})
                    print(json.dumps(summary["collections"][-1]),flush=True)
                finally:
                    for pdf in pdfs.values(): pdf.close()
        finally:
            connections.disconnect("cloud_acceptance_readonly")
    return summary


if __name__ == "__main__":
    # Only reviewed public manifest and private browser evidence are input; no
    # provider/identity tokens are read or returned by this inspector.
    try:
        result = inspect(json.loads(sys.argv[1]), json.load(sys.stdin))
    except AcceptanceError as error:
        print(f"Storage acceptance failed: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as error:
        # Unexpected third-party messages may include credentials or DB URLs.
        print(f"Storage acceptance failed on actual state read: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
    print("ACTUAL_CLOUD_STORAGE_EVIDENCE " + json.dumps(result,sort_keys=True),flush=True)
