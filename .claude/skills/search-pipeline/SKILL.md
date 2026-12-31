---
name: Search Pipeline
description: RAG Modulo search architecture: shared SearchPipeline, conversation REST API, retrieval, rerank, prompt assembly, and inline citations. Trigger when modifying search flow, chat, or MCP integration.
allowed-tools: Read, Grep, Glob, Write, Edit, Bash
---

# Search Pipeline Architecture

## Core Flow

1. Chat: `POST /api/conversations/{id}/messages` -> `require_owned_session` -> `SearchPipeline.run` -> `save_turn`
2. Search: `POST /api/search` -> collection access check -> `SearchPipeline.run` (no conversation writes)
3. Stages: `PipelineResolutionStage` -> `FollowUpRewriteStage` -> `RetrievalStage` -> optional `RerankingStage` -> `GenerationStage`
4. Generation assembles `EVIDENCE` / `QUESTION`, calls the LLM once, then `validate_inline_citations`

## Key Files

- Pipeline: `backend/rag_solution/search/pipeline.py`
- Chat router: `backend/rag_solution/router/conversation_router.py`
- Search router: `backend/rag_solution/router/search_router.py`
- Prompt: `backend/rag_solution/search/prompt_assembly.py`
- Citations: `backend/rag_solution/search/inline_citations.py`
- MCP Gateway: `backend/rag_solution/services/mcp_gateway_client.py`

## Not on the active path

- Legacy `/process` routes
- WebSocket search
- Multi-call Chain of Thought (`chain_of_thought_service.py` is slated for removal)
- `MessageProcessingOrchestrator`
