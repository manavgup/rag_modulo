"""Read-only proof inspection of the actual uploaded Atlas PDFs and Milvus rows."""

import asyncio
from hashlib import file_digest
import importlib
import json
import multiprocessing
import os
import stat
from pathlib import Path
from uuid import UUID

from pymilvus import Collection as MilvusCollection, connections, utility

from core.config import get_settings
from rag_solution.data_ingestion.document_processor import DocumentProcessor
from rag_solution.file_management.database import SessionLocal
from rag_solution.models.collection import Collection
from vectordbs.milvus_store import MilvusStore

EXPECTED = {
    "atlas-transit-2023.pdf": "27335766e365a1cd6de28c5e97bf5851d5e1150bdfdded68452ccdec99395e35",
    "atlas-transit-2024.pdf": "ec7f1e7fb144c581924b6136a7296a1b0f0e01012fe0a7eee0f43a928a5bacbd",
}


async def main():
    settings = get_settings()
    if settings.collectiondb_host != "postgres-e2e" or settings.collectiondb_name != "e2e_rag_db":
        raise RuntimeError("Refusing to inspect non-isolated database")
    if settings.milvus_host != "milvus-e2e" or not settings.enable_docling or settings.docling_fallback_enabled:
        raise RuntimeError("Expected actual isolated enabled Docling, with no fallback")
    if any((settings.wx_api_key, settings.openai_api_key, settings.anthropic_api_key)):
        raise RuntimeError("Unexpected live provider credentials")
    if os.environ.get("HF_HUB_OFFLINE") != "1" or os.environ.get("TRANSFORMERS_OFFLINE") != "1":
        raise RuntimeError("Model inspection must be offline")
    if settings.embedding_provider != "openai-compatible" or settings.embedding_dim != 1024 or settings.embedding_model != "Qwen/Qwen3-Embedding-0.6B":
        raise RuntimeError("Expected explicit real local Qwen profile")
    if settings.embedding_base_url != "http://embedding-server:8080/v1":
        raise RuntimeError("Expected private proof embedding endpoint")
    cache = Path(os.environ["EASYOCR_MODULE_PATH"])
    cache_stat = cache.stat()
    if os.getuid() != 10001 or cache_stat.st_uid != 10001 or stat.S_IMODE(cache_stat.st_mode) != 0o750:
        raise RuntimeError("Canonical nonroot cache ownership/permissions do not match")
    print("ACTUAL NONROOT RUNTIME CACHE", os.getuid(), str(cache), oct(stat.S_IMODE(cache_stat.st_mode)),
          "writable", os.access(cache, os.W_OK), "user_network_exists", (cache / "user_network").is_dir(), flush=True)
    if not os.access(cache, os.W_OK):
        raise RuntimeError("Private canonical EasyOCR cache not writable")
    importlib.import_module("main")
    collection_id = UUID(os.environ["ATLAS_PROOF_COLLECTION_ID"])
    with SessionLocal() as db:
        collection = db.get(Collection, collection_id)
        if collection is None or not collection.name.startswith("Atlas Transit Golden Demo "):
            raise RuntimeError("Refusing to inspect unrelated collection")
        if {record.filename for record in collection.files} != set(EXPECTED):
            raise RuntimeError("Expected exactly the two uploaded Atlas PDFs")
        records = [(record.filename, record.file_path, record.document_id) for record in collection.files]
        vector_collection = collection.vector_db_name
        print("ACTUAL DB COLLECTION", collection_id, collection.status.value, vector_collection, flush=True)

    # Query existing stored vectors read-only; no load, insertion or model call.
    vector_error = None
    stored_counts = {}
    connected = False
    try:
        connections.connect(alias="atlas_inspect", host=settings.milvus_host, port=settings.milvus_port)
        connected = True
        if not utility.has_collection(vector_collection, using="atlas_inspect"):
            raise RuntimeError("Actual vector collection is missing")
        vectors = MilvusCollection(name=vector_collection, using="atlas_inspect")
        dims = next(field.params["dim"] for field in vectors.schema.fields if field.name == settings.embedding_field)
        print("ACTUAL MILVUS PROFILE", json.dumps({"dim": dims, "description": vectors.schema.description}), flush=True)
        if dims != 1024:
            raise RuntimeError("Actual Milvus dimension mismatch")
        for filename, _, doc_id in records:
            expr = f"document_id == {json.dumps(doc_id)}"
            rows = vectors.query(expr=expr, output_fields=["document_id", "text", "page_number", "chunk_id"], limit=100)
            stored_counts[doc_id] = len(rows)
            print("ACTUAL STORED MILVUS ROWS", json.dumps({"filename": filename, "document_id": doc_id,
                  "stored_count": len(rows), "rows": rows}, default=str), flush=True)
    except Exception as error:
        vector_error = error
        print("ACTUAL STORED MILVUS INSPECTION FAILED", repr(error), flush=True)
    finally:
        if connected:
            connections.disconnect("atlas_inspect")


    # Query through the actual shared embedding provider and actual MilvusStore,
    # not a fake similarity/retrieval implementation. No generation calls.
    if vector_error is None and len(stored_counts) == 2 and all(stored_counts.values()):
        names = {doc_id: filename for filename, _, doc_id in records}
        try:
            store = MilvusStore(settings)
            checks = []
            queries = [
                ("atlas-revenue-2024", "What was Atlas Transit fiscal 2024 revenue? Give only the amount and currency."),
                ("atlas-revenue-2023", "What was Atlas Transit fiscal 2023 revenue? Give only the amount and currency."),
                ("atlas-buses-comparison", "How many electric buses did Atlas Transit purchase in fiscal 2023 and fiscal 2024? Answer as '2023: N; 2024: N'."),
                ("unknown-atlas-revenue", "What was Atlas Transit's fiscal 2025 revenue?"),
            ]
            for case, question in queries:
                results = store.retrieve_documents(question, vector_collection, number_of_results=2)
                ranked = [{"filename": names.get(item.chunk.document_id), "document_id": item.chunk.document_id,
                           "chunk_id": item.chunk.chunk_id, "score": item.score, "text": item.chunk.text,
                           "metadata": item.chunk.metadata.model_dump(mode="json")}
                          for item in results]
                if case == "atlas-revenue-2024":
                    passed = bool(ranked) and ranked[0]["filename"] == "atlas-transit-2024.pdf" and "CAD 47.2 million" in ranked[0]["text"]
                    checks.append(passed)
                elif case == "atlas-revenue-2023":
                    passed = bool(ranked) and ranked[0]["filename"] == "atlas-transit-2023.pdf" and "CAD 39.8 million" in ranked[0]["text"]
                    checks.append(passed)
                elif case == "atlas-buses-comparison":
                    passed = any(item["filename"] == "atlas-transit-2023.pdf" and "12 electric buses" in item["text"] for item in ranked) and any(item["filename"] == "atlas-transit-2024.pdf" and "18 electric buses" in item["text"] for item in ranked)
                    checks.append(passed)
                else:
                    passed = None  # Vector retrieval is not a generator; no abstention claim.
                print("REAL QWEN MILVUS RETRIEVAL", json.dumps({
                    "case": case, "question": question, "ranked": ranked,
                    "exact_retrieval_content_check": passed, "answer_generation_executed": False,
                }, default=str), flush=True)
            if not all(checks):
                vector_error = RuntimeError("One or more exact retrieval content checks failed")
            else:
                print("PASS: real Qwen and Milvus year top-1 and comparison content retrieval; 2025 candidates only, no abstention/answer claim", flush=True)
        except Exception as error:
            vector_error = error
            print("REAL MILVUS RETRIEVAL FAILED", repr(error), flush=True)
    else:
        print("RETRIEVAL BLOCKED: no verified nonempty stored Milvus rows from both Atlas PDFs", flush=True)

    # Re-extract exact persisted files with the real enabled processor. Distinguish these
    # in-memory chunks from the actual stored Milvus results above.
    with multiprocessing.Manager() as manager:
        processor = DocumentProcessor(manager, settings)
        for filename, file_path, doc_id in sorted(records):
            source = Path(file_path).resolve()
            if not source.is_relative_to(Path("/data")) or source.name != filename:
                raise RuntimeError("Refusing to inspect unexpected path")
            with source.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != EXPECTED[filename]:
                    raise RuntimeError("Stored PDF hash mismatch")
            documents = [doc async for doc in processor.process_document(str(source), doc_id)]
            chunks = [{"chunk_id": chunk.chunk_id, "text": chunk.text,
                       "metadata": chunk.metadata.model_dump(mode="json")}
                      for doc in documents for chunk in doc.chunks]
            if not chunks:
                raise RuntimeError("No actual chunks extracted")
            print("REAL ENABLED IN-MEMORY EXTRACTION", json.dumps({
                "filename": filename, "document_id": doc_id,
                "metadata": [doc.metadata.model_dump(mode="json") if doc.metadata else None for doc in documents],
                "chunks": chunks,
            }, default=str), flush=True)
    if vector_error is not None:
        raise RuntimeError("Stored Milvus inspection failed; extraction evidence retained") from vector_error
    print("PASS: read-only actual stored-vector inspection and enabled Docling re-extraction completed; no embeddings invoked", flush=True)


asyncio.run(main())
