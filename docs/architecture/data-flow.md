# Data flow

## Chat turn

```mermaid
sequenceDiagram
  participant UI as React UI
  participant API as conversation_router
  participant Auth as require_owned_session
  participant Pipe as SearchPipeline
  participant DB as PostgreSQL

  UI->>API: POST /api/conversations/{id}/messages
  API->>Auth: session + collection ownership
  Auth-->>API: owned session
  API->>DB: load Q/A history
  API->>Pipe: run(question, history)
  Pipe-->>API: SearchResponse
  API->>DB: save_turn
  API-->>UI: ConversationMessageOutput
```

Frontend call: `apiClient.sendConversationMessage`.

## Stateless search

```mermaid
sequenceDiagram
  participant UI as React UI
  participant API as search_router
  participant Pipe as SearchPipeline

  UI->>API: POST /api/search
  API->>Pipe: run(question)
  Pipe-->>API: SearchResponse
  API-->>UI: answer + sources
```

No conversation rows are written.

## Ingestion

1. Upload files to a collection
2. Parse / chunk (Docling when enabled)
3. Embed
4. Store vectors in Milvus
5. Collection becomes ready for search

Per-file stage timings can be stored on the document as `ingestion_timing`.
