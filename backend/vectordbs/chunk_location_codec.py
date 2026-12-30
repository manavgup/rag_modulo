"""Serialize chunk location metadata for vector stores."""

from __future__ import annotations

import json
from typing import Any

from vectordbs.data_types import ChunkProvenanceLocation, DocumentChunkMetadata


def encode_chunk_location(metadata: DocumentChunkMetadata | None) -> str:
    """Encode page list and provenance spans for storage in Milvus VARCHAR."""
    if metadata is None or (not metadata.page_numbers and not metadata.locations):
        return ""
    payload: dict[str, Any] = {
        "page_numbers": metadata.page_numbers,
        "locations": [
            loc.model_dump(exclude_none=True) if isinstance(loc, ChunkProvenanceLocation) else loc
            for loc in (metadata.locations or [])
        ],
    }
    return json.dumps(payload, separators=(",", ":"))


def decode_chunk_location(raw: str | None) -> dict[str, Any]:
    """Decode chunk_location_json from Milvus into plain dicts."""
    if not raw or not str(raw).strip():
        return {"page_numbers": None, "locations": None}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"page_numbers": None, "locations": None}
    if not isinstance(data, dict):
        return {"page_numbers": None, "locations": None}
    page_numbers = data.get("page_numbers")
    locations = data.get("locations")
    if page_numbers is not None and not isinstance(page_numbers, list):
        page_numbers = None
    if locations is not None and not isinstance(locations, list):
        locations = None
    return {"page_numbers": page_numbers, "locations": locations}


def apply_decoded_location(metadata: DocumentChunkMetadata, raw: str | None) -> DocumentChunkMetadata:
    """Merge decoded location JSON into chunk metadata."""
    decoded = decode_chunk_location(raw)
    if decoded["page_numbers"] is None and decoded["locations"] is None:
        return metadata
    updates: dict[str, Any] = {}
    if decoded["page_numbers"] is not None:
        updates["page_numbers"] = decoded["page_numbers"]
        if metadata.page_number is None and decoded["page_numbers"]:
            updates["page_number"] = min(decoded["page_numbers"])
    if decoded["locations"] is not None:
        updates["locations"] = [ChunkProvenanceLocation.model_validate(loc) for loc in decoded["locations"]]
    return metadata.model_copy(update=updates)
