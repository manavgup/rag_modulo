# RAG Modulo

Production-ready modular RAG platform. Upload documents, ask questions, and get answers with inline citations.

- Backend: Python 3.12, FastAPI
- Frontend: React 18, Carbon Design System
- Infra: PostgreSQL, Milvus, object storage, MLflow

[Docs site](https://manavgup.github.io/rag_modulo) · [Quick start](#quick-start) · [Architecture](#architecture) · [Search pipeline](docs/features/search-pipeline.md)

## What it does

RAG Modulo stores your documents in a collection, retrieves the relevant chunks, and generates an answer grounded in that evidence.

Chat and search share one configurable `SearchPipeline`:

1. Resolve the user's pipeline
2. Rewrite follow-up questions for retrieval
3. Retrieve chunks
4. Rerank (optional)
5. Assemble a prompt with `EVIDENCE` and `QUESTION` kept separate
6. Generate one answer with inline `[S#]` citations
7. Validate those citations into `SourceItem.cited`

`POST /api/search` is stateless. Chat uses `POST /api/conversations/{id}/messages` and then saves the turn.

## Quick start

These commands match the current `Makefile`.

### Prerequisites

- Python 3.12
- Poetry 2.5.3 (see `.tool-versions`; `make venv` can install it)
- Node.js 18+
- Docker with Compose V2

### 1. Clone and configure

```bash
git clone https://github.com/manavgup/rag_modulo.git
cd rag_modulo
cp .env.example .env
```

Edit `.env`:

- Set `JWT_SECRET_KEY` (`openssl rand -hex 32`)
- Set an LLM key: `OPENAI_API_KEY` and/or `ANTHROPIC_API_KEY`
- For local UI work without OIDC, set `SKIP_AUTH=true` and `DEVELOPMENT_MODE=true`

WatsonX is being retired ([#919](https://github.com/manavgup/rag_modulo/issues/919)). Do not treat it as a supported default provider.

### 2. Install and start

```bash
make local-dev-setup    # Poetry venv + frontend npm install
make local-dev-infra    # Postgres, Milvus, object storage, MLflow
make local-dev-all      # backend + frontend in the background
make local-dev-status
```

Or start backend and frontend in two terminals:

```bash
make local-dev-backend
make local-dev-frontend
```

### 3. Open the app

| Service | URL |
|---|---|
| Frontend | http://localhost:3000 |
| Backend Swagger | http://localhost:8000/docs |
| MLflow | http://localhost:5001 |
| Object storage console | http://localhost:9001 |

Stop everything with `make local-dev-stop`.

### First question

1. Open http://localhost:3000
2. Create a collection and upload a document
3. Wait until the collection is ready
4. Ask a question in Search

The UI calls:

```http
POST /api/conversations
POST /api/conversations/{session_id}/messages
```

Stateless search:

```http
POST /api/search
```

## Architecture

![System context](docs/assets/diagrams/system-context.png)

```mermaid
flowchart TB
  UI[React UI / CLI] --> API[FastAPI]
  API --> AUTH[Auth + ownership checks]
  AUTH --> SEARCH["POST /api/search"]
  AUTH --> CHAT["POST /api/conversations/{id}/messages"]
  SEARCH --> PIPE[SearchPipeline]
  CHAT --> PIPE
  PIPE --> RES[Resolve pipeline]
  RES --> RW[Follow-up rewrite]
  RW --> RET[Retrieve]
  RET --> RR[Rerank optional]
  RR --> GEN[Assemble prompt + generate]
  GEN --> CITE["Validate [S#] citations"]
  RET --> MILVUS[(Milvus)]
  API --> PG[(PostgreSQL)]
  API --> OBJ[(Object storage)]
  GEN --> LLM[OpenAI / Anthropic]
```

More diagrams: [docs/architecture/diagrams.md](docs/architecture/diagrams.md)

Layers:

- Routers: `backend/rag_solution/router/`
- Search pipeline: `backend/rag_solution/search/`
- Services: `backend/rag_solution/services/`
- Repositories: `backend/rag_solution/repository/`
- Frontend: `frontend/`

## Everyday commands

| Task | Command |
|---|---|
| Install deps | `make local-dev-setup` |
| Infra only | `make local-dev-infra` |
| Full local stack | `make local-dev-all` |
| Status | `make local-dev-status` |
| Stop | `make local-dev-stop` |
| Atomic tests | `make test-atomic` |
| Unit tests | `make test-unit-fast` |
| Integration | `make test-integration` |
| Lint | `make lint` |
| Format | `make format` |

## Docs

- [Getting started](docs/getting-started.md)
- [Search pipeline](docs/features/search-pipeline.md)
- [Architecture](docs/architecture/index.md)
- [API](docs/api/endpoints.md)
- [Configuration](docs/configuration.md)
- [Cloud E2E on AWS and Azure](cloud-e2e/README.md)
- [Contributor guide](CLAUDE.md)

## Deployment notes

- Local/prod Compose: `make prod-start`
- Kubernetes: `deployment/helm/rag-modulo`
- Verified cloud acceptance: AWS and Azure via `.github/workflows/cloud-e2e-acceptance.yml`
- IBM Cloud / Code Engine deployment is retired

## License

MIT
