# Architecture

RAG Modulo is a FastAPI backend, a React frontend, and Dockerized infrastructure.

![System context](../assets/diagrams/system-context.png)

Full set: [Diagrams](diagrams.md)

```mermaid
flowchart TB
  subgraph Clients
    UI[React UI]
    CLI[rag-cli]
  end

  subgraph API
    R[Routers]
    D[Auth dependencies]
  end

  subgraph Search
    P[SearchPipeline]
  end

  subgraph Data
    PG[(PostgreSQL)]
    MV[(Milvus)]
    OS[(Object storage)]
  end

  UI --> R
  CLI --> R
  R --> D
  D --> P
  P --> MV
  R --> PG
  R --> OS
```

## Request ownership

Sessions, collections, and documents are checked against the authenticated user before handler logic runs.

Key dependencies in `backend/rag_solution/core/dependencies.py`:

- `require_authenticated_user`
- `require_owned_session`
- `require_collection_access_for_search`

## Search and chat

Both paths call `SearchPipeline.run`. See [Search pipeline](../features/search-pipeline.md).

| Path | Writes conversation? |
|---|---|
| `POST /api/search` | No |
| `POST /api/conversations/{id}/messages` | Yes, via `save_turn` |

## Code map

| Layer | Path |
|---|---|
| Routers | `backend/rag_solution/router/` |
| Pipeline | `backend/rag_solution/search/` |
| Services | `backend/rag_solution/services/` |
| Repositories | `backend/rag_solution/repository/` |
| Providers | `backend/rag_solution/generation/providers/` |
| Frontend | `frontend/src/` |

## Out of current product scope

- Agentic RAG is not approved
- Chain of Thought multi-call reasoning is off the active search path
- IBM Cloud / Code Engine deployment is retired
