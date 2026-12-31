# Preserve Docling section headings (#890)

## Goal

Keep each chunk’s Docling section heading through ingest, Milvus, search sources, and the Sources UI.

## Flow

```mermaid
flowchart LR
  PDF["PDF with headings"] --> DL["Docling HybridChunker\nchunk.meta.headings"]
  DL --> CC["_create_chunk\nsection_title + headings"]
  CC --> MV["Milvus chunk_location_json"]
  MV --> SB["build_sources_from_chunks\ndocument_name = file - section"]
  SB --> UI["Sources card shows heading"]
```

## Steps

1. HybridChunker already returns `docling_chunk.meta.headings`. `_convert_to_chunks` copies that list into the metadata dict.
2. `_create_chunk` writes `headings` and `section_title` (`headings[-1]`) onto `DocumentChunkMetadata`. Today those keys are dropped here.
3. `encode_chunk_location` stores `section_title` and `headings` in the existing `chunk_location_json` column (same pattern as page/bbox from #1012). `apply_decoded_location` restores them on search.
4. `build_sources_from_chunks` sets `SourceItem.section_title` and, when a heading exists, `document_name = "{filename} - {section_title}"`. `original_document_name` stays the real filename for the PDF viewer.
5. `SourcesAccordion` shows `document_name` (with section) and a section tag.

## Calls

```python
# docling_processor._convert_to_chunks
headings = [str(h).strip() for h in (docling_chunk.meta.headings or []) if str(h).strip()]
chunk_metadata["headings"] = headings
chunk_metadata["section_title"] = headings[-1] if headings else None

# docling_processor._create_chunk
chunk_metadata_dict["headings"] = metadata.get("headings")
chunk_metadata_dict["section_title"] = metadata.get("section_title")

# source_builder.build_sources_from_chunks
section = chunk.metadata.section_title if chunk.metadata else None
document_name = f"{original_name} - {section}" if section else original_name
```

## Acceptance

- Ingest a real PDF whose body sits under known headings via `DoclingProcessor._process_document_sync`.
- Chunks for that body carry the matching `section_title`.
- `build_sources_from_chunks` puts that heading on `section_title` and in `document_name`.
- Codec round-trip keeps `section_title` / `headings` next to page locations.
