# RAG Modulo

Modular RAG platform: collections, retrieval, and cited answers.

## Start here

1. [Quick start](getting-started.md)
2. [Search pipeline](features/search-pipeline.md)
3. [Architecture](architecture/index.md)

## What you can do

- Create a collection and upload documents
- Ask questions in the web UI or with `POST /api/search`
- Continue a conversation with `POST /api/conversations/{id}/messages`
- Inspect sources and PDF locations for cited chunks

![System context](assets/diagrams/system-context.png)

```mermaid
flowchart LR
  U[Upload docs] --> C[Collection ready]
  C --> Q[Ask a question]
  Q --> P[SearchPipeline]
  P --> A["Answer with [S#] citations"]
```

See [Architecture diagrams](architecture/diagrams.md).

## Current stack

- FastAPI backend
- React frontend on port 3000
- PostgreSQL, Milvus, object storage, MLflow
- LLM providers documented for current use: OpenAI and Anthropic

WatsonX is being retired and is not a supported default. IBM Cloud / Code Engine deployment is retired. Agentic RAG is not planned.

## Local URLs

| Service | URL |
|---|---|
| App | http://localhost:3000 |
| API docs | http://localhost:8000/docs |
| MLflow | http://localhost:5001 |
