"""Read actual annual excerpt storage counts and short factual evidence, not full source PDFs."""
import importlib
import json
import os
from hashlib import file_digest
from pathlib import Path
from uuid import UUID

from core.config import get_settings
from pymilvus import Collection as MilvusCollection, connections
from rag_solution.file_management.database import SessionLocal
from rag_solution.models.collection import Collection

expected = {
    "rbc-2024-annual-excerpt-original-p22-33.pdf": ("6a3a0b06b6cbec297873cbc76470725eab7901dcf1a6856816a1572b9c709b93", 22, ["57,344", "16,240"]),
    "rbc-2025-annual-excerpt-original-p24-35.pdf": ("e93c27645cc1214e21e5dd8bf8fbfcdf5fc86b7ebb30fd2f26b00efe721a31f7", 24, ["66,605", "20,369"]),
}
settings = get_settings()
assert settings.collectiondb_host == "postgres-e2e" and settings.collectiondb_name == "e2e_rag_db"
assert settings.milvus_host == "milvus-e2e" and settings.embedding_dim == 1024
importlib.import_module("main")
with SessionLocal() as db:
    collection = db.get(Collection, UUID(os.environ["ANNUAL_PROOF_COLLECTION_ID"]))
    assert collection and collection.name.startswith("Annual Report Real Excerpts ")
    assert {r.filename for r in collection.files} == set(expected)
    vector_name = collection.vector_db_name
    files = [(r.filename, r.file_path, str(r.document_id)) for r in collection.files]
    print("ACTUAL ANNUAL COLLECTION", collection.id, collection.status.value, vector_name, flush=True)
connections.connect(alias="annual_inspect", host=settings.milvus_host, port=settings.milvus_port)
try:
    vectors = MilvusCollection(name=vector_name, using="annual_inspect")
    assert next(f.params["dim"] for f in vectors.schema.fields if f.name == settings.embedding_field) == 1024
    for filename, file_path, document_id in files:
        digest, first_page, facts = expected[filename]
        source = Path(file_path).resolve()
        assert source.is_relative_to(Path("/data")) and source.name == filename
        with source.open("rb") as stream:
            assert file_digest(stream, "sha256").hexdigest() == digest
        rows = vectors.query(expr=f"document_id == {json.dumps(document_id)}", output_fields=["document_id", "text", "page_number", "chunk_id"], limit=500)
        matches = {fact: [{"chunk_id": row["chunk_id"], "excerpt_page": row["page_number"], "mapped_original_page": first_page + row["page_number"] - 1}
                          for row in rows if fact in row["text"]] for fact in facts}
        print("ACTUAL STORED ANNUAL ROWS", json.dumps({"filename":filename,"document_id":document_id,"stored_count":len(rows),"dimensions":1024,"fact_occurrences":matches}), flush=True)
        assert len(rows) > 1, "Document must have more than one stored chunk"
        assert all(matches.values()), "Expected annual report factual values unavailable in stored chunks"
finally:
    connections.disconnect("annual_inspect")
