# Search pipeline

Chat and search share one pipeline: `SearchPipeline` in `backend/rag_solution/search/pipeline.py`.

More views: [Architecture diagrams](../architecture/diagrams.md)

## Flow

```mermaid
flowchart TB
  Q[Question] --> R[PipelineResolutionStage]
  R --> F[FollowUpRewriteStage]
  F --> T[RetrievalStage]
  T --> K[RerankingStage optional]
  K --> G[GenerationStage]
  G --> P["assemble_generation_prompt<br/>EVIDENCE / QUESTION"]
  P --> L[One LLM call]
  L --> C["validate_inline_citations"]
  C --> A["answer + sources[].cited"]
```

Follow-up rewrite runs only when the conversation already has complete Q/A pairs. It rewrites the retrieval query. Generation still uses the original user question.

Rerank runs when `RagPipelineConfig.rerank.enabled` is true.

## HTTP entry points

### Stateless search

```http
POST /api/search
```

Handler: `backend/rag_solution/router/search_router.py`

- Auth: `require_authenticated_user`
- Collection access: `require_collection_access_for_search`
- Calls `SearchPipeline.run`
- Never writes conversation rows

### Chat

```http
POST /api/conversations/{session_id}/messages
```

Handler: `backend/rag_solution/router/conversation_router.py`

- Auth: `require_owned_session`
- Loads history with `complete_qa_pairs_newest_first`
- Ends the read transaction
- Calls `SearchPipeline.run`
- Saves the turn with `save_turn`

The search UI is REST-only. It uses `apiClient.sendConversationMessage` or `apiClient.search`.

## Prompt and citations

Default template:

```text
EVIDENCE:
{context}
QUESTION:
{question}
```

Code: `backend/rag_solution/search/prompt_assembly.py`

The model is asked to cite with `[S1]`, `[S2]`, …. Then:

```python
validate_inline_citations(answer, sources)
```

Unknown `[S#]` markers are stripped. Each `SourceItem.cited` is true only when that id appears in the cleaned answer.

Response shape (`SearchResponse`):

- `answer`
- `sources[]` with `source_id`, `document_name`, `excerpt`, `cited`, page/location fields
- `chunk_provenance[]`
- `rewritten_question`
- `generation_mode`

## What is not on this path

- `POST /api/chat/sessions/{id}/process` is removed
- Multi-call Chain of Thought is not used by `SearchPipeline`
- `chain_of_thought_service.py` may still exist in the tree and is slated for removal
- Optional deep/thinking mode is deferred ([#930](https://github.com/manavgup/rag_modulo/issues/930), [#931](https://github.com/manavgup/rag_modulo/issues/931))
- If a client sends `generation_mode=deep` and the model profile does not support thinking, the API returns HTTP 422

## Related code

| Piece | File |
|---|---|
| Pipeline | `backend/rag_solution/search/pipeline.py` |
| Stages | `backend/rag_solution/services/pipeline/stages/` |
| Prompt | `backend/rag_solution/search/prompt_assembly.py` |
| Citations | `backend/rag_solution/search/inline_citations.py` |
| Sources | `backend/rag_solution/search/source_builder.py` |
