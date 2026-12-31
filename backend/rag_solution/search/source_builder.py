"""Build sources and provenance from prompt-selected chunks."""

import hashlib
from uuid import UUID

from pydantic import UUID4

from rag_solution.search.inline_citations import assign_source_ids
from rag_solution.search.response_schema import ChunkProvenanceItem, SourceBBox, SourceItem, SourceLocation
from vectordbs.data_types import DocumentMetadata, QueryResult


def build_sources_from_chunks(
    chunks: list[QueryResult],
    document_metadata: list[DocumentMetadata],
) -> tuple[list[SourceItem], list[ChunkProvenanceItem]]:
    """Map retrieval hits to SourceItems with real filenames (never chunk UUIDs as names)."""
    meta_by_doc: dict[str, str] = {}
    for doc in document_metadata:
        name = getattr(doc, "document_name", None) or getattr(doc, "title", None)
        doc_id = getattr(doc, "document_id", None)
        if doc_id and name:
            meta_by_doc[str(doc_id)] = str(name)

    sources: list[SourceItem] = []
    provenance: list[ChunkProvenanceItem] = []
    for result in chunks:
        if not result.chunk or not (result.chunk.text or "").strip():
            continue
        chunk = result.chunk
        doc_id = chunk.document_id or result.document_id
        doc_uuid = _coerce_document_uuid(doc_id)
        # Prefer collection file metadata; fall back to stored ingestion name on the chunk.
        stored_name = None
        if chunk.metadata is not None:
            stored_name = getattr(chunk.metadata, "document_name", None) or getattr(chunk.metadata, "title", None)
        original_name = meta_by_doc.get(str(doc_id)) or stored_name or "document"
        # Never surface the chunk UUID as the human-facing document name.
        if original_name == (chunk.chunk_id or ""):
            original_name = meta_by_doc.get(str(doc_id)) or "document"
        page = None
        page_numbers: list[int] | None = None
        locations: list[SourceLocation] | None = None
        section_title = None
        headings: list[str] | None = None
        if chunk.metadata:
            if chunk.metadata.page_number is not None:
                page = int(chunk.metadata.page_number)
            raw_pages = getattr(chunk.metadata, "page_numbers", None)
            if raw_pages:
                page_numbers = [int(p) for p in raw_pages]
                if page is None and page_numbers:
                    page = min(page_numbers)
            raw_locations = getattr(chunk.metadata, "locations", None)
            if raw_locations:
                locations = [_to_source_location(loc) for loc in raw_locations]
            section_title = getattr(chunk.metadata, "section_title", None)
            raw_headings = getattr(chunk.metadata, "headings", None)
            if raw_headings:
                headings = [str(h) for h in raw_headings]
                if not section_title:
                    section_title = headings[-1]
        document_name = f"{original_name} - {section_title}" if section_title else original_name
        sources.append(
            SourceItem(
                source_id="",
                document_name=document_name,
                excerpt=chunk.text or "",
                page_number=page,
                page_numbers=page_numbers,
                locations=locations,
                original_document_name=original_name,
                section_title=section_title,
                headings=headings,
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


def _to_source_location(loc: object) -> SourceLocation:
    if hasattr(loc, "model_dump"):
        data = loc.model_dump()
    elif isinstance(loc, dict):
        data = loc
    else:
        data = {
            "page_no": getattr(loc, "page_no", 0),
            "char_start": getattr(loc, "char_start", None),
            "char_end": getattr(loc, "char_end", None),
            "bbox": getattr(loc, "bbox", None),
        }
    bbox = data.get("bbox")
    source_bbox = None
    if bbox is not None:
        if hasattr(bbox, "model_dump"):
            bbox = bbox.model_dump()
        if isinstance(bbox, dict):
            source_bbox = SourceBBox(
                l=float(bbox["l"]),
                t=float(bbox["t"]),
                r=float(bbox["r"]),
                b=float(bbox["b"]),
                coord_origin=bbox.get("coord_origin", "BOTTOMLEFT"),
            )
    return SourceLocation(
        page_no=int(data.get("page_no") or 0),
        char_start=data.get("char_start"),
        char_end=data.get("char_end"),
        bbox=source_bbox,
    )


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
