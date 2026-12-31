# API schemas

## SearchInput

Used by `POST /api/search`.

```json
{
  "question": "What is this document about?",
  "collection_id": "123e4567-e89b-12d3-a456-426614174000",
  "generation_mode": "fast"
}
```

`user_id` is taken from the authenticated user. Clients should not rely on sending it.

## SearchResponse

```json
{
  "answer": "Revenue was ... [S1]",
  "sources": [
    {
      "source_id": "S1",
      "document_name": "report.pdf",
      "excerpt": "...",
      "chunk_id": "...",
      "document_id": "...",
      "score": 0.91,
      "cited": true,
      "page_number": 4
    }
  ],
  "chunk_provenance": [],
  "rewritten_question": null,
  "generation_mode": "fast",
  "execution_time": 1.23
}
```

Code: `backend/rag_solution/search/response_schema.py`

## Conversation message

`POST /api/conversations/{id}/messages` accepts `content` and returns the saved assistant message, including sources from the same pipeline.
