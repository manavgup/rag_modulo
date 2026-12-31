# Architecture diagrams

These diagrams match current `main`. Mermaid is used for request and pipeline flow. Infrastructure and cloud views are rendered PNGs.

Regenerate the PNGs:

```bash
sudo apt-get install -y graphviz
pip install diagrams
python3 docs/diagrams/generate.py
```

## System context

![System context](../assets/diagrams/system-context.png)

```mermaid
flowchart TB
  U[Users] --> UI[React UI]
  U --> CLI[rag-cli]
  UI --> API[FastAPI]
  CLI --> API
  API --> PG[(PostgreSQL)]
  API --> MV[(Milvus)]
  API --> FS[Uploaded files]
  MV --> OBJ[(RustFS / S3)]
  API --> LLM[OpenAI / Anthropic]
  API --> EMB[Embeddings]
```

## Search pipeline

```mermaid
flowchart TB
  Q[Question] --> R[Resolve pipeline]
  R --> F[Follow-up rewrite]
  F --> T[Retrieve]
  T --> K{Rerank enabled?}
  K -->|yes| RR[Rerank]
  K -->|no| G[Generate]
  RR --> G
  G --> P["EVIDENCE / QUESTION prompt"]
  P --> L[One LLM call]
  L --> C["Validate [S#] citations"]
  C --> A["answer + sources.cited"]
```

Details: [Search pipeline](../features/search-pipeline.md)

## Chat request

```mermaid
sequenceDiagram
  participant UI as React UI
  participant API as /api/conversations
  participant Auth as require_owned_session
  participant Pipe as SearchPipeline
  participant DB as PostgreSQL
  UI->>API: POST /{id}/messages
  API->>Auth: ownership check
  API->>DB: load history
  API->>Pipe: run
  Pipe-->>API: SearchResponse
  API->>DB: save_turn
  API-->>UI: assistant message
```

## Ingestion

![Ingestion flow](../assets/diagrams/ingestion-flow.png)

```mermaid
flowchart TB
  U[Upload] --> API["POST /api/collections/{id}/documents"]
  API --> FS[Store files]
  FS --> D[Docling / chunk]
  D --> E[Embed]
  E --> M[(Milvus)]
  D --> T[ingestion_timing]
```

## Local infrastructure

![Local infrastructure](../assets/diagrams/local-infra.png)

## Cloud E2E

Verified acceptance deploys a disposable VM, then reaches the app through an SSH tunnel. App ports stay on loopback.

### AWS

![AWS cloud E2E](../assets/diagrams/cloud-aws.png)

### Azure

![Azure cloud E2E](../assets/diagrams/cloud-azure.png)

See [cloud-e2e/README.md](https://github.com/manavgup/rag_modulo/blob/main/cloud-e2e/README.md).
