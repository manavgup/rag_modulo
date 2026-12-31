# Environment variables

The backend reads `.env` from the repository root. Start from `.env.example`.

## Core

| Variable | Notes |
|---|---|
| `JWT_SECRET_KEY` | Required |
| `LLM_PROVIDER` | Use `openai` or `anthropic` |
| `OPENAI_API_KEY` | Needed for OpenAI |
| `ANTHROPIC_API_KEY` | Needed for Anthropic |
| `SKIP_AUTH` | Development only |
| `DEVELOPMENT_MODE` | Development only |

## Data

| Variable | Notes |
|---|---|
| `COLLECTIONDB_HOST` | `localhost` for local dev |
| `COLLECTIONDB_PORT` | Compose publishes `5432` |
| `VECTOR_DB` | Default `milvus` |
| `MILVUS_HOST` | `localhost` for local backend |
| `EMBEDDING_MODEL` | Embedding model name |

## Retrieval

| Variable | Notes |
|---|---|
| `NUMBER_OF_RESULTS` | Chunks retrieved |
| `ENABLE_RERANKING` | Optional rerank |
| `RERANKER_TOP_K` | Chunks kept after rerank |

WatsonX variables may still exist while retirement is in progress. They are not the supported default.
