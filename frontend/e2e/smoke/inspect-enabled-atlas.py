"""Read-only proof inspection of the actual uploaded Atlas PDFs and Milvus rows."""

import asyncio
from hashlib import file_digest
import importlib
import json
import multiprocessing
import os
from pathlib import Path
from uuid import UUID

from pymilvus import Collection as MilvusCollection, connections, utility

from core.config import get_settings
from rag_solution.data_ingestion.document_processor import DocumentProcessor
from rag_solution.file_management.database import SessionLocal
from rag_solution.models.collection import Collection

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
    connected = False
    try:
        connections.connect(alias="atlas_inspect", host=settings.milvus_host, port=settings.milvus_port)
        connected = True
        if not utility.has_collection(vector_collection, using="atlas_inspect"):
            raise RuntimeError("Actual vector collection is missing")
        vectors = MilvusCollection(name=vector_collection, using="atlas_inspect")
        for filename, _, doc_id in records:
            expr = f"document_id == {json.dumps(doc_id)}"
            rows = vectors.query(expr=expr, output_fields=["document_id", "text", "page_number", "chunk_id"], limit=100)
            print("ACTUAL STORED MILVUS ROWS", json.dumps({"filename": filename, "document_id": doc_id,
                  "stored_count": len(rows), "rows": rows}, default=str), flush=True)
    except Exception as error:
        vector_error = error
        print("ACTUAL STORED MILVUS INSPECTION FAILED", repr(error), flush=True)
    finally:
        if connected:
            connections.disconnect("atlas_inspect")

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
