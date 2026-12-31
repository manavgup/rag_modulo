# Components

## Frontend

- React 18 + Carbon
- Search UI: `frontend/src/components/search/LightweightSearchInterface.tsx`
- API client: `frontend/src/services/apiClient.ts`

## Backend routers

See `backend/rag_solution/router/` and [API endpoints](../api/endpoints.md).

## Search

- `SearchPipeline`
- Stage implementations in `backend/rag_solution/services/pipeline/stages/`
- Prompt, citations, and source building in `backend/rag_solution/search/`

## Data

- PostgreSQL: users, collections, conversations, metadata
- Milvus: vectors
- Object storage: files used by Milvus and related services
- Local filesystem: uploaded collection documents

## Providers

OpenAI and Anthropic are the documented current providers. WatsonX is being retired.
