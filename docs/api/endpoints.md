# API endpoints

Base URL: `http://localhost:8000`

Interactive docs: http://localhost:8000/docs

Most routes require a JWT unless `SKIP_AUTH=true` in development.

## Search

```http
POST /api/search
```

```json
{
  "question": "What was revenue in 2024?",
  "collection_id": "123e4567-e89b-12d3-a456-426614174000"
}
```

Response includes `answer`, `sources`, `chunk_provenance`, `rewritten_question`, and `generation_mode`.

## Conversations

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/conversations` | List sessions |
| POST | `/api/conversations` | Create session |
| GET | `/api/conversations/{id}` | Get session |
| PUT | `/api/conversations/{id}` | Update session |
| DELETE | `/api/conversations/{id}` | Delete session |
| GET | `/api/conversations/{id}/messages` | List messages |
| POST | `/api/conversations/{id}/messages` | Ask a question in the session |

`POST /api/conversations/{id}/messages` runs `SearchPipeline` and saves the turn.

The legacy `/api/chat` router is removed. Use `/api/conversations`.

## Collections and files

Prefix: `/api/collections`

Used to create collections, upload files, check status, download files, and delete documents.

## Auth

Prefix: `/api/auth`

OIDC login, token, userinfo, CLI/device flows. Development can bypass with `SKIP_AUTH=true`.

## Other routers

| Prefix | Purpose |
|---|---|
| `/api/users` | Users, prompts, pipelines, providers |
| `/api/podcasts` | Podcast generation |
| `/api/voices` | Custom voices |
| `/api/dashboard` | Dashboard stats |
| `/api/v1/mcp` | MCP gateway |
| `/api/token-warnings` | Token warnings |
| `/api/teams` | Teams |
| `/api/agents` | Agent registry (SPIFFE). Not an approved agentic RAG product |

## Health

See `backend/rag_solution/router/health_router.py` under `/api`.
