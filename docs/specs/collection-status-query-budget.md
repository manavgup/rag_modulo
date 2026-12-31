# Collection status query budget (#473)

Status: implementation spec.  
Goal: processing status changes do not reload collections with user/file JOINs.

```mermaid
flowchart TB
  UP["Upload to existing collection"] --> NAME["Read vector_db_name only"]
  NAME --> PROC["Set status PROCESSING"]
  PROC --> DONE["Set status COMPLETED or ERROR"]
  DONE --> ROW["UPDATE collections SET status"]
```

## What happens today

Measured on main against Postgres:

- `CollectionRepository.get` is 1 SELECT with LEFT OUTER JOINs to users and files.
- `CollectionRepository.update` is 2 JOIN SELECTs plus 1 UPDATE.
- A PROCESSING then COMPLETED pair is 6 JOIN SELECTs and 2 UPDATEs.
- `upload_file_and_process` loads the full collection only to read `vector_db_name`.

## Change

- Status updates run one `UPDATE collections SET status=... WHERE id=...`.
- Upload reads `vector_db_name` with `get_by_id_scalar`.
- Full collection reads used by the API stay unchanged.

## Acceptance

- PROCESSING + COMPLETED status updates issue 2 UPDATEs and 0 JOIN SELECTs.
- Missing collection still raises not found.
- `get_collection` still returns files and user ids.
- Collection status in the database matches the last update.
