# Milvus chunk location schema (Stage 6a)

New Milvus collections created after this change include a `chunk_location_json` VARCHAR field on each vector row. The JSON payload stores:

- `page_numbers`: sorted list of 1-based page indices touched by the chunk
- `locations`: list of `{page_no, char_start, char_end, bbox}` objects from Docling provenance

Existing collections **do not** pick up the field automatically. Re-create the collection (or run a full re-ingest into a new collection) so ingestion writes location metadata. Search against legacy collections continues to work with `page_number` only.