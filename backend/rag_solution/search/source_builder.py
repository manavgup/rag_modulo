"""Build sources and provenance from prompt-selected chunks."""

import hashlib
from uuid import UUID

from pydantic import UUID4

from rag_solution.search.inline_citations import assign_source_ids
from rag_solution.search.response_schema import ChunkProvenanceItem, SourceItem
from vectordbs.data_types import DocumentMetadata, QueryResult


def build_sources_from_chunks(
    chunks: list[QueryResult],
    document_metadata: list[DocumentMetadata],
) -> tuple[list[SourceItem], list[ChunkProvenanceItem]]:
    meta_by_doc: dict[str, str] = {}
    for doc in document_metadata:
        name = getattr(doc, "document_name", None) or "unknown"
        if hasattr(doc, "document_id"):
            meta_by_doc[str(doc.document_id)] = name  # type: ignore[attr-defined]

    sources: list[SourceItem] = []
    provenance: list[ChunkProvenanceItem] = []
    for result in chunks:
        if not result.chunk or not (result.chunk.text or "").strip():
            continue
        chunk = result.chunk
        doc_id = chunk.document_id or result.document_id
        doc_uuid = _coerce_document_uuid(doc_id)
        original_name = meta_by_doc.get(str(doc_id), chunk.chunk_id or "document")
        page = None
        if chunk.metadata and chunk.metadata.page_number is not None:
            page = int(chunk.metadata.page_number)
        sources.append(
            SourceItem(
                source_id="",
                document_name=original_name,
                excerpt=chunk.text or "",
                page_number=page,
                chunk_id=chunk.chunk_id or "",
                document_id=doc_uuid,
                score=float(result.score or 0.0),
            )
        )
        provenance.append(
            ChunkProvenanceItem(
                chunk_id=chunk.chunk_id or "",
                document_id=doc_uuid,
                used_in_prompt=True,
                score=float(result.score or 0.0),
            )
        )
    sources = assign_source_ids(sources)
    return sources, provenance


def _coerce_document_uuid(document_id: str | None) -> UUID4:
    if not document_id:
        return UUID(int=0)
    try:
        parsed = UUID(str(document_id))
        if parsed.version == 4:
            return parsed
    except ValueError:
        pass
    digest = hashlib.md5(str(document_id).encode()).digest()
    versioned = bytearray(digest)
    versioned[6] = (versioned[6] & 0x0F) | 0x40
    versioned[8] = (versioned[8] & 0x3F) | 0x80
    return UUID(bytes=bytes(versioned))
