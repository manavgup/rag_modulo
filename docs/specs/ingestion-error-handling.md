# Ingestion error handling (#451)

Phone spec. Epic for silent ingestion failure. On current `main` with Docling:

- Token-limit silent reindex failure from 2025 is **not** the live failure mode: HybridChunker caps chunks (`CHUNKING_MAX_TOKENS`).
- Live failures: corrupt PDF and unsupported `.exe` are accepted (HTTP 200), then background processing fails.
- Collection becomes `error`, but the user never sees the processor error.

## Target

```mermaid
flowchart TD
  IN[Incoming file] --> EXT{Allowed extension?}
  EXT -->|no| REJ[HTTP 400 with supported types]
  EXT -->|yes| ING[Ingest]
  ING -->|fail| KEEP[Persist error on the file]
  KEEP --> SHOW[API + UI show the error]
```

## Steps

1. Reject unsupported extensions at upload using the processor map (`.pdf,.docx,.pptx,.html,.htm,.png,.jpg,.jpeg,.tiff,.txt,.xlsx,.md` when Docling is on; `.md` follows `.txt` if the processor accepts it).
2. Keep #449 persistence so a corrupt allowed file stores the processor error.
3. Keep #450 UI so that error is visible.

Do **not** add a `background_jobs` table or WebSocket job channel. Collection + file status already cover tracking.

## Acceptance

- Upload `malware.exe`: HTTP 400, collection unchanged, UI shows the rejection.
- Upload `corrupt.pdf`: accepted, then file/collection `error` with the processor message.
- Valid document still reaches `completed`.
