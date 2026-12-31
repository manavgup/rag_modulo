# Search config query budget

Status: implementation spec.  
Goal: one search or chat turn loads config once, on the request session.

```mermaid
flowchart TB
  REQ["POST /api/search or chat turn"] --> AUTH["Auth + ownership"]
  AUTH --> LOAD["Load pipeline config once"]
  LOAD --> RET["Retrieve: embeddings reuse request session"]
  RET --> GEN["Generate: reuse loaded config"]
  GEN --> OUT["Same answer and sources"]
```

## What happens today

A search request re-reads the same rows:

1. `require_collection_access_for_search` loads the collection, then `user_can_query` loads every collection the user can see.
2. `PipelineResolutionStage` loads the default pipeline; `provider` is lazy-loaded.
3. Retrieval looks up the collection again. `get_embeddings_for_vector_store()` calls `create_session_factory()`, which opens a **new engine and session**.
4. `GenerationStage._validate_configuration` loads the pipeline, provider, parameters, user, and models again. `_get_templates` loads the RAG template.
5. Chat follow-up rewrite calls `_validate_configuration` a second time.
6. If the default pipeline has `retriever='hybrid'` and `config_metadata` NULL, `PipelineConfigOutput` validation fails. `get_default_pipeline` returns None, and resolution **inserts a new default pipeline**.

## Change

- Read hybrid pipelines even when `config_metadata` is NULL. Keep the hybrid metadata check on **input** only.
- `user_can_query` checks membership for that collection only. Ownership is unchanged.
- Load the default pipeline with its provider in the resolution stage and keep it on `SearchContext`.
- Generation and follow-up rewrite reuse that loaded config.
- Retrieval uses the collection already loaded for auth when the vector name is known; otherwise one collection lookup.
- Embeddings use the request session during search/chat. Ingestion still opens `SessionLocal` on the existing engine. No new engine per query.

## Acceptance

- Search and chat answers stay the same for the same fixture corpus.
- A user without collection membership still gets 403.
- Hybrid + NULL metadata search succeeds and does not insert a pipeline.
- Search SQL count is at most 12, on one engine.
- Chat follow-up SQL count is at most 19, on one engine.
- Before this change, the same Postgres HTTP measurement was 18 SQL / 3 sessions for search and 35 SQL for a follow-up chat turn.
