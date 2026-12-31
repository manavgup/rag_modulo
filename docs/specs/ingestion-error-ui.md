# Ingestion error UI (#450)

Phone spec. Depends on collection status already on `main`. Clear file errors need the #449 API fields when present.

## What happens today

```mermaid
flowchart LR
  UP[Add Documents] --> OKToast[Upload Complete]
  OKToast --> ROW[Document badge ready]
  BG[Background fail] --> BADGE[Collection badge error]
  BADGE --> NONE[No error text]
```

Reproduced on current UI:

- Failed `corrupt.pdf` shows collection `error` and document `ready`.
- Create-with-files lists the new collection as `created` with `0 documents`.
- Upload toast says success; the page does not poll.

## Target

```mermaid
flowchart TD
  UP[Upload] --> POLL[Poll GET collection]
  POLL -->|processing| WAIT[Show processing]
  POLL -->|completed| DONE[Show completed]
  POLL -->|error| ERR[Banner + file error + toast]
```

## Steps

1. After upload or create-with-files, poll `GET /api/collections/{id}` until `completed` or `error`.
2. Map `file.status` and `file.error_message` into the documents table.
3. If collection `status=error`, show `error_message` (or `Document ingestion failed`) on the detail page.
4. Toast the same error. Do not call a failed ingest “Upload Complete”.
5. Collections list shows `error_message` under an error collection when the API provides it.

## Acceptance

- Corrupt PDF: detail page shows collection `error`, document `error`, and a visible error sentence.
- Valid TXT: document status moves off `ready`/`processing` to `completed`.
- Create corrupt collection: list does not stay at `created` / `0 documents` after processing finishes.
