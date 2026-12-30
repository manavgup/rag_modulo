"""Verify persisted Docling chunks, Milvus vectors, and citations inside the backend container.

Reads {"manifest": ..., "results": ...} on stdin and prints one JSON document on stdout.
"""

import hashlib
import json
import logging
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any
from uuid import UUID

OUTPUT = sys.stdout
sys.stdout = sys.stderr
logging.disable(logging.CRITICAL)

import fitz  # noqa: E402
from pymilvus import Collection as MilvusCollection  # noqa: E402
from pymilvus import connections  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

import rag_solution.models  # noqa: E402
import rag_solution.models.pipeline  # noqa: E402,F401
from core.config import get_settings  # noqa: E402
from rag_solution.file_management.database import SessionLocal, engine  # noqa: E402
from rag_solution.models.collection import Collection  # noqa: E402
from rag_solution.models.llm_model import LLMModel  # noqa: E402
from rag_solution.models.llm_provider import LLMProvider  # noqa: E402

EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
GENERATION_MODEL = "Qwen/Qwen3-1.7B"
GENERATION_URL = "http://generation.rag-e2e.internal:8081/v1"
DIMENSIONS = 1024


def require(condition: Any, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def has_amount(value: str, amount: str) -> bool:
    plain = amount.replace(",", "")
    return re.search(rf"(?<![\d.,])(?:{amount}|{plain})(?!\d|[.,]\d)", value) is not None


def verify(payload: dict[str, Any]) -> dict[str, Any]:
    manifest = {d["filename"]: d for d in payload["manifest"]["documents"]}
    results = payload["results"]
    settings = get_settings()
    engine.echo = False

    require(settings.embedding_provider == "openai-compatible", "Embedding provider is not local")
    require(settings.embedding_model == EMBEDDING_MODEL, "Unexpected embedding model")
    require(settings.embedding_dim == DIMENSIONS, "Unexpected embedding dimension")
    require(settings.enable_docling and not settings.docling_fallback_enabled, "Docling is not enforced")
    require(
        not (settings.wx_api_key or settings.openai_api_key or settings.anthropic_api_key),
        "External LLM credentials are configured",
    )

    summary: dict[str, Any] = {"status": "PASSED", "collections": [], "citations_verified": 0}
    connections.connect(alias="verify", host=settings.milvus_host, port=settings.milvus_port)
    try:
        with SessionLocal() as db:
            db.execute(text("SET TRANSACTION READ ONLY"))
            providers = db.scalars(select(LLMProvider).where(LLMProvider.is_active.is_(True))).all()
            require(
                len(providers) == 1 and providers[0].is_default and providers[0].base_url == GENERATION_URL,
                "Generation provider is not the local Qwen server",
            )
            models = db.scalars(select(LLMModel).where(LLMModel.provider_id == providers[0].id)).all()
            require(
                any(m.model_id == GENERATION_MODEL and m.is_default for m in models),
                "Generation model is not Qwen3-1.7B",
            )
            summary["generation_model"] = GENERATION_MODEL
            summary["embedding_model"] = EMBEDDING_MODEL

            for record in results["collections"]:
                collection = db.get(Collection, UUID(record["id"]))
                require(
                    collection is not None and collection.vector_db_name == record["vector_db_name"],
                    f"{record['company']} collection not found",
                )
                vectors = MilvusCollection(name=collection.vector_db_name, using="verify")
                dim = next(f.params["dim"] for f in vectors.schema.fields if f.name == settings.embedding_field)
                require(dim == DIMENSIONS, f"Milvus dimension is {dim}")
                vectors.load()

                rows: dict[str, dict[str, Any]] = {}
                per_doc: dict[str, int] = defaultdict(int)
                pages: dict[str, set[int]] = defaultdict(set)
                iterator = vectors.query_iterator(
                    batch_size=128,
                    expr="",
                    output_fields=["document_id", "chunk_id", "text", "page_number", settings.embedding_field],
                    consistency_level="Strong",
                )
                try:
                    while batch := iterator.next():
                        for row in batch:
                            vector = row[settings.embedding_field]
                            require(
                                len(vector) == DIMENSIONS and all(math.isfinite(v) for v in vector) and any(vector),
                                "Invalid stored vector",
                            )
                            require(row["chunk_id"] not in rows, "Duplicate chunk_id in Milvus")
                            require(row["text"].strip(), "Empty stored chunk")
                            rows[row["chunk_id"]] = {k: row[k] for k in ("document_id", "text", "page_number")}
                            per_doc[row["document_id"]] += 1
                            pages[row["document_id"]].add(row["page_number"])
                finally:
                    iterator.close()

                ui_files = {f["document_id"]: f for f in record["files"]}
                require(set(per_doc) == set(ui_files), f"{record['company']} Milvus documents do not match uploads")
                files = []
                pdfs = {}
                for stored in collection.files:
                    doc = manifest[stored.filename]
                    doc_id = str(stored.document_id)
                    ui = ui_files[doc_id]
                    path = Path(stored.file_path)
                    with path.open("rb") as stream:
                        require(
                            hashlib.file_digest(stream, "sha256").hexdigest() == doc["sha256"],
                            f"{stored.filename} stored bytes differ from the original",
                        )
                    pdf = fitz.open(path)
                    pdfs[doc_id] = pdf
                    require(len(pdf) == doc["pages"], f"{stored.filename} page count mismatch")

                    meta = stored.file_metadata or {}
                    require(meta.get("producer") == "IBM Docling", f"{stored.filename} was not processed by Docling")
                    docling_chunks = int(meta.get("total_chunks") or 0)
                    milvus_vectors = per_doc[doc_id]
                    require(docling_chunks > 0, f"{stored.filename} has no Docling chunks")
                    require(
                        docling_chunks == milvus_vectors == ui["chunk_count"],
                        f"{stored.filename} counts differ: docling={docling_chunks} "
                        f"milvus={milvus_vectors} ui={ui['chunk_count']}",
                    )
                    covered = {p for p in pages[doc_id] if 1 <= p <= doc["pages"]}
                    require(
                        max(covered, default=0) >= doc["pages"] * 0.9,
                        f"{stored.filename} chunks do not span the full report",
                    )
                    file_row = {
                        "filename": stored.filename,
                        "document_id": doc_id,
                        "producer": meta["producer"],
                        "docling_chunks": docling_chunks,
                        "milvus_vectors": milvus_vectors,
                        "ui_chunk_count": ui["chunk_count"],
                        "pages_covered": len(covered),
                        "sha256": doc["sha256"],
                    }
                    timing = meta.get("ingestion_timing")
                    if isinstance(timing, dict) and timing:
                        file_row["ingestion_timing"] = timing
                    files.append(file_row)

                expected_total = sum(f["docling_chunks"] for f in files)
                require(len(rows) == expected_total, f"{record['company']} collection vector total mismatch")

                stage7 = bool(results.get("stage7") or results.get("mode") == "stage7")
                for search in (s for s in results["searches"] if s["collection_id"] == record["id"]):
                    label = search.get("filename") or search.get("id") or search.get("query") or "search"
                    for citation in search["citations"]:
                        row = rows.get(citation.get("chunk_id") or "")
                        require(row is not None, f"{label} citation chunk is not stored in Milvus")
                        require(row["document_id"] == citation["document_id"], "Citation document mismatch")
                        # SourceItem.page_number is int | None — only enforce when the citation carries a page.
                        cit_page = citation.get("page_number")
                        if cit_page is not None:
                            require(row["page_number"] == cit_page, "Citation page mismatch")
                        require(
                            row["text"].startswith(citation["excerpt"])
                            or citation["excerpt"] in row["text"],
                            "Citation excerpt is not the stored chunk",
                        )
                        require(1 <= row["page_number"] <= len(pdfs[row["document_id"]]), "Citation page out of range")
                        summary["citations_verified"] += 1
                    filename = search.get("filename")
                    support = search.get("supporting_citation")
                    expected_amount = search.get("expected_amount")
                    if not filename or filename not in manifest:
                        require(stage7, f"{label} is missing a manifest filename")
                        continue
                    doc = manifest[filename]
                    amount = expected_amount or doc["fact"]["amount"]
                    if stage7 and not expected_amount:
                        continue
                    require(support and support.get("chunk_id"), f"{label} is missing a supporting citation")
                    row = rows[support["chunk_id"]]
                    require(
                        ui_files[row["document_id"]]["filename"] == doc["filename"],
                        f"{doc['filename']} supporting citation comes from another report",
                    )
                    require(has_amount(row["text"], amount), "Supporting chunk lacks the expected figure")
                    pdf = pdfs[row["document_id"]]
                    page = row["page_number"]
                    # A Docling chunk may continue onto the following page.
                    span = " ".join(pdf[p - 1].get_text() for p in range(page, min(page + 2, len(pdf)) + 1))
                    require(
                        has_amount(span, amount),
                        f"{doc['filename']} page {page} does not contain {amount}",
                    )

                for pdf in pdfs.values():
                    pdf.close()
                summary["collections"].append(
                    {
                        "company": record["company"],
                        "vector_db_name": collection.vector_db_name,
                        "dimensions": dim,
                        "docling_chunks": expected_total,
                        "milvus_vectors": len(rows),
                        "files": files,
                    }
                )
    finally:
        connections.disconnect("verify")
    return summary


if __name__ == "__main__":
    try:
        result = verify(json.load(sys.stdin))
    except Exception as error:
        OUTPUT.write(json.dumps({"status": "FAILED", "error": f"{type(error).__name__}: {error}"}) + "\n")
        OUTPUT.flush()
        sys.exit(1)
    OUTPUT.write(json.dumps(result) + "\n")
    OUTPUT.flush()
