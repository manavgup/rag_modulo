# Issue 871: prefer the year named in the query

Status: spec for the fix.

## Problem

A collection can hold more than one annual report. A query that names one fiscal year still returns chunks from the other year's report.

Live before, IBM 2024 + IBM 2025 in one collection:

Query: `What was IBM's total revenue for 2024 in millions of dollars?`

| Source | Document |
|---|---|
| S1 | ibm-2024-full.pdf |
| S2 | **ibm-2025-full.pdf** |
| S3-S8 | ibm-2024-full.pdf |

The answer was correct (`$62,753`), but S2 is an unrelated FY2025 citation.

A 2025 query returned 8/8 sources from the 2025 report. A query with no year returned both years.

## Flow

```mermaid
flowchart LR
  Q[Question] --> Y{Exactly one year named?}
  Y -->|no| R[Keep retrieved chunks]
  Y -->|yes| F[Drop chunks whose filename names a different year]
  F --> M[Build document metadata]
  R --> M
```

## Steps

1. Retrieve candidates as today.
2. Read years from the search question (`2024`, `2025`, ...).
3. If the question names exactly one year, drop a chunk when its source filename contains a different year.
4. Keep a chunk when the filename has no year, or the same year.
5. If that filter would remove every chunk, keep the original list.
6. Questions with no year, or more than one year, stay unchanged.

## Code

New helper: `backend/rag_solution/search/year_preference.py`

```python
prefer_query_year(question, results, filename_by_document_id) -> list[QueryResult]
```

Call it in `RetrievalStage.execute` after `retrieve_documents_by_id`, using filenames from `file_management_service.get_files_by_collection`.

## Acceptance

- Unit: one named year drops the other year's chunks; zero or two years leave the list unchanged; empty filter keeps the original list.
- Live after: the IBM 2024 query returns sources only from `ibm-2024-full.pdf`.
- Live: the no-year query still returns both reports.
- Live: the IBM 2025 query still returns the 2025 report.

## Measured

Before, IBM 2024 query sources: 7 from `ibm-2024-full.pdf`, 1 from `ibm-2025-full.pdf` (S2).

After: 8 from `ibm-2024-full.pdf`, 0 from 2025. Answer still `$62,753`.

No-year query after the fix still returns both reports (5 from 2024, 3 from 2025).
