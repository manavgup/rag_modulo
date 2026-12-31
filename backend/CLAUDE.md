# Backend Development

## Patterns

- Service Layer: business logic in `rag_solution/services/`, dependency injection via constructors
- Repository Pattern: data access in `rag_solution/repository/`, SQLAlchemy models in `rag_solution/models/`
- Router Layer: FastAPI endpoints in `rag_solution/router/`, thin controllers delegating to services
- Provider System: LLM providers in `rag_solution/generation/providers/`, common interface pattern

## Search Pipeline

- Shared pipeline: `backend/rag_solution/search/pipeline.py` (`SearchPipeline`)
- Stages: resolution → follow-up rewrite → retrieval → optional rerank → generation
- Chat: `POST /api/conversations/{id}/messages` then `save_turn`
- Search: `POST /api/search` (no conversation writes)
- Prompt assembly keeps `EVIDENCE` and `QUESTION` separate
- Inline `[S#]` citations are validated into `SourceItem.cited`
- Chain of Thought is off the active path. `chain_of_thought_service.py` may still exist and is slated for removal
- See `docs/features/search-pipeline.md`

## Docker

- Backend Dockerfile: `Dockerfile.backend` (multi-stage: Poetry -> slim runtime)
- Cache invalidation: builder stage uses static CACHE_BUST, runtime uses dynamic BACKEND_CACHE_BUST
- CI uses content-based hash: `hashFiles('backend/**/*.py', 'pyproject.toml', 'poetry.lock')`
- See `docs/troubleshooting/docker.md` for cache issues

## Logging

- Use `from core.enhanced_logging import get_logger` (not stdlib logging)
- Structured context: `from core.logging_context import log_operation, pipeline_stage_context`
- Full docs: `docs/development/logging.md`
