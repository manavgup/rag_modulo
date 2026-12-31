# Configuration

Copy the template and edit values:

```bash
cp .env.example .env
```

The backend loads `.env` from the repository root.

## Required for local use

| Variable | Purpose |
|---|---|
| `JWT_SECRET_KEY` | Signs auth tokens |
| `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` | Answer generation |
| `LLM_PROVIDER` | `openai` or `anthropic` |
| `COLLECTIONDB_*` | PostgreSQL connection |
| `VECTOR_DB` | Default `milvus` |
| `MILVUS_HOST` / `MILVUS_PORT` | Vector store |

## Local auth bypass

Development only:

```bash
SKIP_AUTH=true
DEVELOPMENT_MODE=true
```

Never enable `SKIP_AUTH` in production. The backend refuses that combination.

## Retrieval and rerank

```bash
NUMBER_OF_RESULTS=10
ENABLE_RERANKING=true
RERANKER_TOP_K=5
```

## Embeddings

Default embedding model is set by `EMBEDDING_MODEL`. An optional OpenAI-compatible local embedding server can be selected with `EMBEDDING_PROVIDER=openai-compatible`.

## WatsonX

WatsonX settings may still appear in `.env.example` while retirement is in progress. Do not treat WatsonX as a supported default provider.

## Frontend

```bash
REACT_APP_API_URL=http://localhost:8000
```
