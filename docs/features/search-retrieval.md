# Search and retrieval

Current search is `SearchPipeline`, not the old 6-stage Chain of Thought flow.

Read the full description: [Search pipeline](search-pipeline.md).

## Retrieval

- Default vector DB: Milvus (`VECTOR_DB=milvus`)
- Other stores exist in `backend/vectordbs/` (Elasticsearch, Pinecone, Weaviate, Chroma)
- Default retrieval count: `NUMBER_OF_RESULTS`
- Optional rerank: `ENABLE_RERANKING`, `RERANKER_TOP_K`

## Follow-up questions

On later conversation turns, `FollowUpRewriteStage` rewrites the retrieval query from prior **user** turns. The generated answer still uses the original question plus selected history.

## Citations

Answers use inline `[S#]` markers. The backend validates them and sets `SourceItem.cited`.
