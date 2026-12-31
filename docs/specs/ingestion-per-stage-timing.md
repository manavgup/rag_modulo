# Per-stage ingestion timing (#928)

Status: **implemented**. Documents can store `ingestion_timing` after ingest.

## Goal

Record wall-clock timing per ingested file for each pipeline stage so cloud E2E and operators can see where time is spent (Docling vs embedding vs Milvus) without changing ingestion outputs.

## Stages (seconds, non-negative floats, rounded to 3 decimal places in storage)

| Field | Meaning |
|-------|---------|
| `docling_convert_seconds` | Docling `DocumentConverter.convert` (0 for non-Docling processors) |
| `chunking_seconds` | HybridChunker / chunk assembly after convert |
| `embedding_seconds` | **Allocated** share of one batch embedding wall-clock (not per-file isolated measurement) |
| `vector_store_insert_seconds` | **Allocated** share of one batch Milvus insert wall-clock (not per-file isolated measurement) |
| `total_seconds` | End-to-end for this file from parse start through store allocation |

## Counts

| Field | Meaning |
|-------|---------|
| `page_count` | Docling page count captured at parse time (`_parse_page_count`), else metadata `total_pages` |
| `chunk_count` | Total chunks indexed for the file |
| `embedding_request_count` | Per-file share of batch HTTP embedding requests (allocated by chunk count) |
| `embedding_request_count_batch_total` | Total embedding HTTP requests for the ingest call |
| `embedding_batch_size` | Configured `EMBEDDING_BATCH_SIZE` for local batches |

## Persistence and logs

- Each completed file logs one JSON line prefixed with `ingestion_file_timing`.
- The same object is stored on `files.file_metadata.ingestion_timing` after processing.
- On failure, partial stages are kept and `failed_stage` + `error` are set.

## E2E evidence

- `storage_verification.collections[].files[]` carries `ingestion_timing`.
- `acceptance-results.json` may include `ingestion_timing_rows` for the HTML evidence locker table.
- Acceptance gates (citation counts, storage match) are unchanged.

## Constraints

- No change to chunk text, embeddings, or vector IDs.
- Timing uses `time.perf_counter()` only; negligible overhead.
- Batch embed/store times are split proportionally by per-file chunk counts. Metadata includes
  `embedding_seconds_note` and `vector_store_insert_seconds_note` explaining allocation.
- Parse stages (`docling_convert_seconds`, `chunking_seconds`) are measured per file (sequential or
  concurrent worker thread).