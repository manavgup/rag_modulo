#!/usr/bin/env python3
"""Print Milvus chunk_location_json for Stage 6 evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path

from pymilvus import Collection, connections


def main() -> None:
    meta_path = Path("/opt/cursor/artifacts/stage-6/evidence-meta.json")
    if os.environ.get("STAGE6_COLLECTION_ID"):
        vector_name = json.loads(
            Path("/opt/cursor/artifacts/stage-6/evidence-meta.json").read_text()
            if meta_path.exists()
            else "{}"
        ).get("vector_db_name")
        if not vector_name:
            import urllib.request

            cid = os.environ["STAGE6_COLLECTION_ID"]
            req = urllib.request.Request(
                f"http://127.0.0.1:8000/api/collections/{cid}",
                headers={"Authorization": "Bearer dev-bypass-auth"},
            )
            vector_name = json.loads(urllib.request.urlopen(req, timeout=30).read())["vector_db_name"]
        document_id = os.environ["STAGE6_DOCUMENT_ID"]
        target_page = os.environ.get("STAGE6_PAGE", "45")
    else:
        meta = json.loads(meta_path.read_text())
        vector_name = meta["vector_db_name"]
        document_id = meta.get("annual_document_id") or meta.get("document_id")
        target_page = os.environ.get("STAGE6_PAGE", "45")
    connections.connect(alias="default", host="127.0.0.1", port=19530)
    coll = Collection(vector_name)
    coll.load()
    rows = coll.query(
        expr=f'document_id == "{document_id}"',
        output_fields=["chunk_id", "page_number", "chunk_location_json", "text"],
        limit=100,
    )
    match = [
        r
        for r in rows
        if str(r.get("page_number")) == str(target_page)
        or "STAGE6_BRAVO_MARKER" in (r.get("text") or "")
    ]
    print(json.dumps(match[:3] or rows[:3], indent=2))


if __name__ == "__main__":
    main()