# Upload file query budget (#470)

Status: implementation spec.  
Goal: one file upload writes the file row once and reuses that record.

```mermaid
flowchart TB
  UP["Upload file"] --> DISK["Write bytes to storage"]
  DISK --> INS["INSERT files row"]
  INS --> OUT["Return FileOutput"]
  OUT --> PATH["Use FileOutput.file_path"]
  PATH --> PROC["Queue document processing"]
```

## What happens today

Measured on main against Postgres, one upload plus path lookup:

1. `FileRepository.create` INSERT, then `session.refresh()` SELECT by id.
2. `_upload_files_and_trigger_processing` ignores the returned `FileOutput` and calls `get_file_path`, which SELECTs the same row by filename.

That is 1 INSERT + 2 SELECTs per file.

## Change

- Build `FileOutput` after flush, then commit. The insert already has id, path, and metadata.
- After `upload_and_create_file_record`, use `file_record.file_path`. Do not look the file up again.

## Acceptance

- Upload of one file issues 1 INSERT into `files` and 0 SELECTs from `files`.
- Returned `FileOutput.file_path` matches the stored path.
- Download path lookup by filename still works.
