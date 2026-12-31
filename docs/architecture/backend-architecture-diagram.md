# Backend diagram

```mermaid
flowchart TB
  R[Routers] --> D[Auth dependencies]
  D --> P[SearchPipeline]
  D --> S[Other services]
  P --> ST[Stages]
  S --> REPO[Repositories]
  REPO --> PG[(PostgreSQL)]
  ST --> MV[(Milvus)]
  ST --> LLM[LLM providers]
```
