# Pipeline architecture

Current search uses `SearchPipeline`. See [Search pipeline](../features/search-pipeline.md).

```mermaid
flowchart LR
  A[Resolve] --> B[Follow-up rewrite]
  B --> C[Retrieve]
  C --> D[Rerank optional]
  D --> E[Generate + cite]
```

Legacy stages such as query enhancement and Chain of Thought reasoning are not on the active `SearchPipeline` path.
