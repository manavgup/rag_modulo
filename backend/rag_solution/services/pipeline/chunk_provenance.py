"""Helpers for recording which retrieved chunks were sent to the LLM."""

from __future__ import annotations

from typing import Any

from rag_solution.services.pipeline.search_context import SearchContext
from vectordbs.data_types import QueryResult

EXCERPT_MAX_CHARS = 500


def chunk_descriptor(result: QueryResult, *, include_excerpt: bool = True) -> dict[str, Any] | None:
    """Build a JSON-serializable descriptor for one query result chunk."""
    chunk = result.chunk
    if not chunk or not chunk.chunk_id:
        return None

    page_number = None
    meta_chunk_id = None
    if chunk.metadata is not None:
        page_number = getattr(chunk.metadata, "page_number", None)
        meta_chunk_id = getattr(chunk.metadata, "chunk_id", None)

    descriptor: dict[str, Any] = {
        "chunk_id": meta_chunk_id or chunk.chunk_id,
        "document_id": str(chunk.document_id) if chunk.document_id else None,
        "page_number": page_number,
        "score": result.score,
    }
    if include_excerpt and chunk.text:
        descriptor["excerpt"] = chunk.text[:EXCERPT_MAX_CHARS]
    return descriptor


def chunk_descriptors_from_results(results: list[QueryResult], *, include_excerpt: bool = True) -> list[dict[str, Any]]:
    """Map query results to provenance descriptors (preserving order)."""
    descriptors: list[dict[str, Any]] = []
    for result in results:
        desc = chunk_descriptor(result, include_excerpt=include_excerpt)
        if desc is not None:
            descriptors.append(desc)
    return descriptors


def merge_chunk_provenance(context: SearchContext, **updates: Any) -> None:
    """Merge keys into context.metadata['chunk_provenance']."""
    provenance = dict(context.metadata.get("chunk_provenance") or {})
    provenance.update(updates)
    context.metadata["chunk_provenance"] = provenance


def exclude_chunks_by_id(results: list[QueryResult], exclude_ids: set[str]) -> list[QueryResult]:
    """Drop query results whose chunk_id is in exclude_ids."""
    if not exclude_ids:
        return results

    filtered: list[QueryResult] = []
    for result in results:
        chunk = result.chunk
        if not chunk:
            continue
        chunk_id = chunk.chunk_id
        if chunk.metadata is not None:
            meta_id = getattr(chunk.metadata, "chunk_id", None)
            if isinstance(meta_id, str):
                chunk_id = meta_id
        if chunk_id and chunk_id in exclude_ids:
            continue
        filtered.append(result)
    return filtered
