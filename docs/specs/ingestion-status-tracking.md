# Ingestion status tracking (#449)

Phone spec. Current `main` already moves collection status `created → processing → completed|error`. Users still cannot see per-file progress or why a file failed.

## What happens today

```mermaid
flowchart LR
  UI[Upload] --> API[POST documents]
  API --> BG[Background process_documents]
  BG --> COL[collections.status]
  COL --> GET[GET collection]
  GET --> UI2[UI]
```

- Upload returns HTTP 200 immediately.
- `GET /api/collections/{id}` returns collection status and files with **no file status and no error text**.
- Failed files stay in `files.file_metadata = {}`.
- Create-with-files returns the collection snapshot from **before** upload (`status=created`, `files=[]`).

## Target

```mermaid
flowchart TD
  UP[Upload files] --> MARK[Mark each file processing]
  MARK --> BG[Background ingest]
  BG -->|ok| OK[File completed + collection completed]
  BG -->|fail| BAD[File error + error text + collection error]
  OK --> GET[GET collection returns file status]
  BAD --> GET
```

## Steps

1. On upload, write `file_metadata.ingestion_status = processing` for each new file.
2. On ingest success, write `completed` for those files.
3. On ingest failure, write `error` and `ingestion_error` (the exception text) for those files, and keep collection `error`.
4. `FileInfo` / `FileOutput` expose `status` and `error_message`.
5. `CollectionOutput.error_message` is the first file error when the collection is in `error`.
6. `POST /with-files` returns `get_collection()` after upload so status is `processing` and files are present.
7. `GET /api/collections/{id}` checks collection ownership before returning error text.

Calls:

- `CollectionService._upload_files_and_trigger_processing` → `FileManagementService.set_ingestion_state`
- `CollectionService.process_documents` success/fail paths → same setter
- `CollectionRepository._collection_to_output` maps metadata onto `FileInfo`

## Acceptance

- Valid `.txt` upload: collection `processing` then `completed`; file `status=completed`.
- Corrupt `.pdf` upload: HTTP 200, then collection `error`; file `status=error` and non-empty `error_message`.
- Create-with-files response includes the uploaded file and `status=processing`.
