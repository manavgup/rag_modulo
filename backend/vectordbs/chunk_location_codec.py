"""Serialize chunk location metadata for vector stores."""

from __future__ import annotations

import json
from typing import Any

from vectordbs.data_types import ChunkProvenanceLocation, DocumentChunkMetadata


def encode_chunk_location(metadata: DocumentChunkMetadata | None) -> str:
    """Encode page list, provenance spans, and section headings for Milvus VARCHAR."""
    if metadata is None:
        return ""
    if not metadata.page_numbers and not metadata.locations and not metadata.section_title and not metadata.headings:
        return ""
    payload: dict[str, Any] = {
        "page_numbers": metadata.page_numbers,
        "locations": [
            loc.model_dump(exclude_none=True) if isinstance(loc, ChunkProvenanceLocation) else loc
            for loc in (metadata.locations or [])
        ],
        "section_title": metadata.section_title,
        "headings": metadata.headings,
    }
    return json.dumps(payload, separators=(",", ":"))


def decode_chunk_location(raw: str | None) -> dict[str, Any]:
    """Decode chunk_location_json from Milvus into plain dicts."""
    empty = {"page_numbers": None, "locations": None, "section_title": None, "headings": None}
    if not raw or not str(raw).strip():
        return empty
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return empty
    if not isinstance(data, dict):
        return empty
    page_numbers = data.get("page_numbers")
    locations = data.get("locations")
    section_title = data.get("section_title")
    headings = data.get("headings")
    if page_numbers is not None and not isinstance(page_numbers, list):
        page_numbers = None
    if locations is not None and not isinstance(locations, list):
        locations = None
    if section_title is not None and not isinstance(section_title, str):
        section_title = None
    if headings is not None and not isinstance(headings, list):
        headings = None
    return {
        "page_numbers": page_numbers,
        "locations": locations,
        "section_title": section_title,
        "headings": headings,
    }


def apply_decoded_location(metadata: DocumentChunkMetadata, raw: str | None) -> DocumentChunkMetadata:
    """Merge decoded location JSON into chunk metadata."""
    decoded = decode_chunk_location(raw)
    if (
        decoded["page_numbers"] is None
        and decoded["locations"] is None
        and decoded["section_title"] is None
        and decoded["headings"] is None
    ):
        return metadata
    updates: dict[str, Any] = {}
    if decoded["page_numbers"] is not None:
        updates["page_numbers"] = decoded["page_numbers"]
        if metadata.page_number is None and decoded["page_numbers"]:
            updates["page_number"] = min(decoded["page_numbers"])
    if decoded["locations"] is not None:
        updates["locations"] = [ChunkProvenanceLocation.model_validate(loc) for loc in decoded["locations"]]
    if decoded["section_title"] is not None:
        updates["section_title"] = decoded["section_title"]
    if decoded["headings"] is not None:
        updates["headings"] = [str(h) for h in decoded["headings"]]
    return metadata.model_copy(update=updates)
