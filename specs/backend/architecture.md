# Backend Architecture Spec

Status: implemented on current `main`, with leftovers noted below.

- FastAPI API layer; DI service layer; repository pattern
- Pydantic v2 models; async I/O
- Data: Postgres, Milvus (default vector DB), object storage
- Search and chat share `SearchPipeline`
- Ownership checks on sessions, collections, and documents

Leftovers still in code (not current product docs): WatsonX provider files, Chain of Thought service files, deprecated `/api/chat` router.
