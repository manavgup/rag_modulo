# Bulk question insert queries (#471)

Status: implementation spec.  
Goal: inserting N suggested questions does not run N refresh SELECTs.

```mermaid
flowchart TB
  GEN["Generated questions"] --> ADD["add_all"]
  ADD --> FLUSH["flush: ids and created_at loaded"]
  FLUSH --> COMMIT["commit"]
  COMMIT --> RET["Return the same question objects"]
```

## What happens today

Measured on main against Postgres: `create_questions` for 15 questions runs 1 INSERT and 15 `session.refresh()` SELECTs.

`expire_on_commit` is true, so a bare commit without keeping loaded state would still SELECT once per question on the next attribute read.

## Change

- Set `collection_id`, `add_all`, `flush` so ids and `created_at` are present.
- Expunge the loaded objects, then commit.
- Return those objects. No per-row refresh.

## Acceptance

- Inserting 15 questions issues 1 INSERT and 0 SELECTs.
- Returned rows have id, question text, and `created_at`.
- A later `get_questions_by_collection` returns the same 15 questions.
