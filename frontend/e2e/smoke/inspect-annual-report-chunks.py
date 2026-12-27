"""Read actual IBM/RBC persisted chunk vectors and validate captured citation against stored text."""
import base64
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

manifest=json.loads(base64.b64decode(os.environ["ANNUAL_PROOF_MANIFEST"]))
metadata={e["full_filename"]:e for e in manifest["documents"]}
assert {e["company"] for e in metadata.values()}=={"ibm2025","rbc2025"}
settings=get_settings()
assert settings.collectiondb_host=="postgres-e2e" and settings.collectiondb_name=="e2e_rag_db"
assert settings.milvus_host=="milvus-e2e" and settings.embedding_dim==1024
importlib.import_module("main")
with SessionLocal() as db:
    collection=db.get(Collection,UUID(os.environ["ANNUAL_PROOF_COLLECTION_ID"]))
    assert collection and collection.name.startswith("Full Annual Reports IBM and RBC ")
    assert {r.filename for r in collection.files}==set(metadata)
    vector_name=collection.vector_db_name
    files=[(r.filename,r.file_path,str(r.document_id)) for r in collection.files]
    print("ACTUAL IBM RBC COLLECTION",collection.id,collection.status.value,vector_name,flush=True)
ui_counts=json.loads(os.environ.get("ANNUAL_UI_COUNTS","{}"))
checks=[]
all_rows={}
connections.connect(alias="annual_inspect",host=settings.milvus_host,port=settings.milvus_port)
try:
    vectors=MilvusCollection(name=vector_name,using="annual_inspect")
    assert next(f.params["dim"] for f in vectors.schema.fields if f.name==settings.embedding_field)==1024
    for filename,file_path,document_id in files:
        expected_count=ui_counts.get(document_id)
        meta=metadata[filename]
        source=Path(file_path).resolve()
        assert source.is_relative_to(Path("/data")) and source.name==filename
        with source.open("rb") as stream:
            assert file_digest(stream,"sha256").hexdigest()==meta["full_sha256"]
        iterator=vectors.query_iterator(batch_size=256,expr=f"document_id == {json.dumps(document_id)}",output_fields=["document_id","text","page_number","chunk_id"],consistency_level="Strong")
        rows=[]
        try:
            while batch:=iterator.next():
                rows.extend(batch)
        finally:
            iterator.close()
        assert all(r["document_id"]==document_id for r in rows)
        assert len({r["chunk_id"] for r in rows})==len(rows)
        all_rows[document_id]=rows
        facts=["67,535"] if meta["company"]=="ibm2025" else ["66,605","20,369"]
        matches={fact:[{"chunk_id":r["chunk_id"],"original_page":r["page_number"]}
                       for r in rows if fact in r["text"]] for fact in facts}
        print("ACTUAL STORED IBM RBC ROWS",json.dumps({"filename":filename,"document_id":document_id,"stored_count":len(rows),"ui_chunk_count":expected_count,"dimensions":1024,"fact_occurrences":matches}),flush=True)
        checks.append(len(rows)>1 and len(rows)==expected_count and all(matches.values()))
finally:
    connections.disconnect("annual_inspect")

# Only actual captured model citation can be checked against persisted source text.
encoded=os.environ.get("ANNUAL_QUERY_RESULT","")
if encoded:
    result=json.loads(base64.b64decode(encoded))
    citations=result.get("structured_answer",{}).get("citations",[]) if isinstance(result.get("structured_answer"),dict) else []
    if not citations:
        citations=result.get("metadata",{}).get("search_metadata",{}).get("structured_answer",{}).get("citations",[])
    rbc_id=next(docid for filename,_,docid in files if metadata[filename]["company"]=="rbc2025")
    normalize=lambda value:" ".join(str(value).split())
    valid=False
    for citation in citations:
        if citation.get("document_id")!=rbc_id or citation.get("page_number")!=25 or not citation.get("chunk_id") or "20,369" not in citation.get("excerpt",""):
            continue
        for row in all_rows[rbc_id]:
            if row["chunk_id"]==citation["chunk_id"] and row["page_number"]==25 and normalize(citation["excerpt"]) in normalize(row["text"]):
                valid=True
    print("ACTUAL STRICT STORED RBC CITATION",json.dumps({"valid":valid,"document_id":rbc_id,"required_original_page":25,"observed_count":len(citations)}),flush=True)
    checks.append(valid)
assert len(checks)>=2 and all(checks), "Actual stored count/fact/citation check failed"
