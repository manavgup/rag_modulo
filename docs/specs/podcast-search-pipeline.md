# Podcast retrieval on SearchPipeline (#893)

Podcast generation retrieves collection chunks through the same `SearchPipeline` that search and chat use. The leftover `PipelineService.execute_pipeline` path is removed.

```mermaid
flowchart TD
  UI["Podcast UI: pick owned collection"] --> API["POST /api/podcasts/generate or /generate-script"]
  API --> OWN["JWT user_id + collection_service.user_can_query"]
  OWN --> RET["PodcastService._retrieve_content"]
  RET --> PIPE["SearchPipeline.retrieve"]
  PIPE --> RES["PipelineResolutionStage"]
  RES --> RW["FollowUpRewriteStage"]
  RW --> VEC["RetrievalStage → Milvus"]
  VEC --> TXT["Format chunk text for script prompt"]
  TXT --> LLM["LLM writes HOST/EXPERT script"]
  LLM --> OUT["Script / audio for the owner"]
```

## Steps

1. Authenticated user starts podcast or script generation for a collection.
2. Service checks the user can query that collection. Other users get not-found and no retrieval.
3. `_retrieve_content` builds the podcast query and calls `SearchPipeline.retrieve` with `top_k` for the chosen duration. Rerank stays off so coverage stays at `top_k`.
4. Retrieved chunk text is formatted as `[Document N]: …` and sent to the existing script LLM.
5. `SearchService.search_for_podcast`, `_retrieve_for_podcast`, and `PipelineService.execute_pipeline` are deleted. Search and chat keep `SearchPipeline.run`.

## Calls

```python
# backend/rag_solution/services/podcast_service.py
if not self.collection_service.user_can_query(user_id, collection_id):
    raise NotFoundError(...)

pipeline = SearchPipeline(self.settings, self.search_service.pipeline_service, self.search_service)
chunks = await pipeline.retrieve(
    PipelineRequest(question=podcast_query, collection_id=collection_id, user_id=user_id,
                    config_metadata={"top_k": top_k}),
    cfg,  # retrieve.top_k = top_k, rerank = None
)
```

```python
# backend/rag_solution/search/pipeline.py
async def retrieve(self, request: PipelineRequest, cfg: RagPipelineConfig) -> list[QueryResult]:
    # resolve → rewrite → retrieve; no GenerateStage
```

## Acceptance

- Podcast generation for a collection retrieves through `SearchPipeline.retrieve` and still produces a HOST/EXPERT script.
- A user who cannot query the collection cannot retrieve its chunks.
- `execute_pipeline` is gone from `PipelineService`.
