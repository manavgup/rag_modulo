# Request SQL budget (target)

Epic: [#1051](https://github.com/manavgup/rag_modulo/issues/1051).  
Status: **spec only**. Do not implement in this PR.  
Acceptance: `tests/integration/spec/test_request_query_target.py`, `tests/unit/architecture/`, `tests/integration/spec/test_request_query_architecture.py`.

Goal: a warm **search** uses **at most 2** Postgres statements; a warm **chat turn** uses **at most 4**. Auth is production JWT (`SKIP_AUTH=false`). JWT decode does **0** SQL.

Chat stays a thin endpoint over `SearchPipeline.run`. No WatsonX. No agentic RAG.

---

## Measured baseline (real Postgres, JWT)

Counted with a SQLAlchemy `before_cursor_execute` listener. `BEGIN` / `COMMIT` / `ROLLBACK` are not counted.

| Path | `main` today | After #1018, JWT | After #1018, SKIP_AUTH | Target |
|---|---|---|---|---|
| Search | 16 | **10** | 12 | **≤ 2** warm |
| Chat follow-up | 33 | **17** | 19 | **≤ 4** warm |
| Search, non-member | 2 | 2 | 2 | **≤ 2**, still 403 |

The 12 / 19 figures include two SKIP_AUTH-only statements (`users` lookup + `prompt_templates` in `get_or_create_user`). Production JWT never runs those. This spec uses the JWT numbers.

Warm JWT search after #1018, in order:

1. `CollectionRepository.get` — JOIN `files` + `user_collection`
2. `user_can_query` — `user_collection` row
3. `PipelineConfigRepository.get_user_default`
4. `LLMParametersRepository.get_default_parameters`
5. `LLMParameters.user` `lazy="selectin"` → `users`
6. `LLMProviderRepository.get_provider_by_id`
7. `get_models_by_provider`
8. `PromptTemplateService.get_by_type` (`RAG_QUERY`)
9. `retrieve_documents_by_id` — `collections` again after rollback
10. `generate_document_metadata` — `files` again

Chat adds: session ownership, membership again, history, collection JOIN again, two `INSERT`s, two `refresh` SELECTs, one `expire_on_commit` reload.

On this JWT warm path, `OpenAILLM.initialize_client` did **not** re-read the provider (factory cache). Cold provider init still can.

---

## Service inventory

32 modules in `backend/rag_solution/services/` (`__init__.py` excluded). Lines from `wc -l`.

**Who constructs:** `deps` = `core/dependencies.py`. `inside` = another service. `router` = constructed in a router. `none` = no production constructor.

**DB / request:** reads on a JWT search or chat turn. `off path` = that module is not used by `POST /api/search` or `POST /api/conversations/{id}/messages`.

| Module | Lines | Who constructs it | DB reads on search/chat |
|---|---|---|---|
| `agent_service.py` | 505 | deps `get_agent_service` | off path (`agents`) |
| `answer_synthesizer.py` | 165 | inside `ChainOfThoughtService` | off path (CoT only) |
| `chain_of_thought_service.py` | 610 | inside `SearchService`, `ConversationService` | off path on fast search; CoT builds 4 helpers |
| `collection_service.py` | 1073 | deps; inside `SearchService`, `PipelineService`, podcast deps | search: collection JOIN files/members + all user collections. Chat: same twice. **7** nested services |
| `config_cache.py` | 75 | **none** | **0**. Dead. See caches table |
| `conversation_service.py` | 1221 | deps `get_conversation_service` | chat HTTP path uses repository, not this service. **5** nested services |
| `conversation_summarization_service.py` | 451 | deps | off path |
| `dashboard_service.py` | 449 | `dashboard_router` | off path |
| `entity_extraction_service.py` | 437 | inside `ConversationService` | off path on current chat turn |
| `file_management_service.py` | 437 | deps; inside collection/pipeline/search/voice | search: `files` by collection after retrieval |
| `llm_model_service.py` | 157 | inside collection, factory, token tracking, user provider, system init | search: models by provider (once or twice) |
| `llm_parameters_service.py` | 190 | deps; inside collection, pipeline, question, factory, ConfigCache | search: default params + `users` selectin |
| `llm_provider_service.py` | 287 | deps; inside search, pipeline, conversation, CoT, factory, system init | search: provider by id; factory may re-read by name |
| `mcp_gateway_client.py` | 639 | `mcp_router` | off path (HTTP, no SQL) |
| `output_validator_service.py` | 263 | **none** in backend | **0**. Tests only |
| `pipeline_service.py` | 1137 | deps `get_pipeline_service`; inside `SearchService`, `UserProviderService` | search: default pipeline, then config re-reads. **5** nested services |
| `podcast_service.py` | 1613 | deps `get_podcast_service` | off path |
| `prompt_template_service.py` | 312 | deps; inside user, collection, pipeline, question, factory, podcast, ConfigCache | search: RAG template. SKIP_AUTH also loads all user templates |
| `question_decomposer.py` | 162 | inside `ChainOfThoughtService` | off path |
| `question_service.py` | 1012 | deps; inside `CollectionService`, conversation deps | constructor builds a fresh `LLMProviderFactory`. Search itself does not query questions |
| `runtime_config_service.py` | 306 | `runtime_config_router` | off path |
| `search_service.py` | 938 | deps `get_search_service` / `get_search_pipeline` | builds pipeline + collection. **7** nested services |
| `source_attribution_service.py` | 274 | inside `ChainOfThoughtService` | off path |
| `system_initialization_service.py` | 284 | `main.py` lifespan | startup only |
| `team_service.py` | 91 | deps | off path |
| `token_tracking_service.py` | 327 | deps token-warning router; inside search, conversation, CoT | search may construct it; budget path does not need a config read |
| `user_collection_interaction_service.py` | 115 | **none** in backend | **0**. Tests only |
| `user_collection_service.py` | 124 | deps; `collection_router`; inside `CollectionService` | membership via `CollectionService.user_can_query` |
| `user_provider_service.py` | 291 | inside `UserService`, `CollectionService` | user create / defaults, not warm search |
| `user_service.py` | 257 | deps; auth router; SKIP_AUTH mock user | JWT search: **0**. SKIP_AUTH: user + templates |
| `user_team_service.py` | 47 | deps; inside `TeamService` | off path |
| `voice_service.py` | 553 | deps | off path |

Services that construct other services (`Service(` calls):

| Parent | Count | Nested services |
|---|---|---|
| `search_service.py` | **7** | FileManagement, Collection, Pipeline, LLMProvider, ChainOfThought, TokenTracking, UserService |
| `collection_service.py` | **7** | UserCollection, FileManagement, UserProvider, PromptTemplate, LLMParameters, Question, LLMModel |
| `pipeline_service.py` | **5** | LLMParameters, PromptTemplate, LLMProvider, FileManagement, Collection |
| `conversation_service.py` | **5** | Search, ChainOfThought, LLMProvider, TokenTracking, EntityExtraction |

Each nested constructor gets its own DB session handle. None of them share a process-level config object. That is why the same tables are read again later in the same request.

Core design flaw: services construct services. `core/dependencies.py` must become the only composition root. Until collaborators are injected, a request context or shared store cannot reach the nested objects.

### Existing singletons / caches

| Object | Scope today | Callers | Verdict |
|---|---|---|---|
| `core/config.py` `get_settings` `@lru_cache` | process | whole app | **Only true app-wide singleton on the JWT search/chat path.** Holds env settings, not per-user pipeline/provider/params/template |
| `services/config_cache.py` `ConfigCache` | request (`__init__(db)`) | **zero production callers**. Added in `ee921416` / PR #780 for #777 | Dead on the request path. Unit tests exist: `tests/unit/services/test_config_cache.py` (4 tests). The earlier attempt never reduced queries because nothing called it |
| `generation/providers/factory.py` `LLMProviderFactory._instances` | one factory object | constructed fresh in **10** production places: `question_service.py:57`, `pipeline_service.py:205` and `:624`, `search_service.py:179`, `podcast_service.py:698`, `entity_extraction_service.py:213`, `conversation_summarization_service.py:304`, `vectordbs/utils/embeddings.py:262`, `doc_utils.py:47`, `main.py:148` | Cache dies with the service. A new factory re-runs `initialize_client` → provider-by-name + models. That is the provider re-read |
| `core/request_context.py` `RequestContext` | request (`ContextVar`) | auth middleware | Caches JWT user dict only. **0** SQL saved on config tables |
| `core/spiffe_auth.py` `_authenticator` | process | SPIFFE / agent auth | Off the JWT search/chat path |
| `core/enhanced_logging.py` `_logging_service` | process | logging | Off the SQL budget |
| `core/device_flow.py` `_device_flow_storage` | process | device login | Off the SQL budget |
| `vectordbs/utils/watsonx_refactored.py` `WatsonXClient._instances` | process | WatsonX helpers | WatsonX is being removed. Do not build the new cache on it |
| `search/tokenizer_loader.py` `@lru_cache` | process | prompt budgeting | Tokenizer only. Not a config store |

---

## Target budget

**Search (warm cache):**

1. One combined collection + membership query.
2. At most one `files` query for source names / metadata.

Config comes from the process-level per-user store: **0** SQL.

**Search (cold cache):** the 2 above, plus **exactly 1** config load. Total **≤ 3**.

**Chat turn (warm):**

1. Session + ownership + recent history in **1** query.
2. The search path above (**≤ 2**).
3. **1** multi-row `INSERT` for the user message and the assistant message.

Total **≤ 4**. Cold cache: **≤ 5**.

A non-member search still returns **403** (collection exists) or **404** (no collection / chat session not owned). Denied search uses the same **≤ 2** budget and never retrieves or generates.

---

## Why the current target needed two corrections

1. **12 / 19 is SKIP_AUTH.** JWT search is 10 and JWT chat is 17 after #1018. The target itself (2 and 4) still holds.
2. **In-process cache + TTL + invalidate-on-write is not safe across workers.** Worker A updates a prompt or API key and drops its own cache. Worker B keeps the old object until TTL. Search would keep using a revoked key or an old prompt. TTL only bounds the bug; it does not close it.
3. **`ConfigCache` never ran.** PR #780 added a request-scoped cache with no production caller, so query counts did not move. A new request-scoped cache would still re-read config on every request.
4. **`LLMProviderFactory._instances` is not process-wide.** Ten call sites build a fresh factory, so the instance cache cannot stop a later provider re-read.

Simplest correct option: keep the in-process dict, invalidate locally on write, and `NOTIFY user_config_invalidate, '<user_id>'` (or `'*'` for a shared provider/model write). Each worker `LISTEN`s and drops that key. TTL (60s) is only a missed-NOTIFY backstop. No Redis.

Checking a `config_version` column on every request would add 1 SQL and miss the 0-query warm cache.

---

## Combined authorization query

Search (`require_collection_access_for_search`):

```sql
SELECT c.id, c.vector_db_name, c.status, c.is_private,
       uc.user_id AS member_id
FROM collections c
LEFT JOIN user_collection uc
  ON uc.collection_id = c.id AND uc.user_id = :user_id
WHERE c.id = :collection_id
```

- No row → **404**
- Row, `member_id` IS NULL → **403**
- Row, member, `status = COMPLETED` → continue
- Other status → **400** (same readiness gate as today)

Copy `id`, `vector_db_name`, `status` into the request context as scalars. Rollback cannot expire them.

Chat (`require_owned_session`):

```sql
SELECT s.id, s.user_id, s.collection_id,
       m.id, m.role, m.content, m.created_at
FROM conversation_sessions s
LEFT JOIN conversation_messages m ON m.session_id = s.id
WHERE s.id = :session_id AND s.user_id = :user_id
ORDER BY m.created_at DESC
LIMIT 1000
```

No row → **404**. Then the same collection membership query as search. History is copied to plain `QAPair` values before rollback.

---

## Request context (load once)

```python
@dataclass(frozen=True)
class RequestContext:
    user_id: UUID
    collection_id: UUID
    vector_db_name: str
    collection_status: str
    files: tuple[FileMeta, ...]
    config: UserSearchConfig
    history_pairs: tuple[QAPair, ...]
```

`SearchPipeline.run`, `retrieve_documents_by_id`, and `generate_document_metadata` read this object. They do not re-query `collections` or `files`.

`UserSearchConfig` holds pipeline, provider credentials, default models, LLM parameters, and the RAG template as plain values.

---

## Cache

Replace dead `ConfigCache`. Do not revive it. It is request-scoped and unused.

**One** process-level store: `UserSearchConfigStore`.

- Key: `user_id`
- Warm hit: return the object, 0 SQL
- Miss: **one** SQL that joins default pipeline, provider, models, default LLM parameters, and RAG template; store; return
- Write path: update DB, drop local key, `NOTIFY`
- Shared provider/model write: `NOTIFY` `'*'`, every worker clears the dict
- Delete `backend/rag_solution/services/config_cache.py` and `tests/unit/services/test_config_cache.py` in the same PR that adds the store

**One** process-level `LLMProviderFactory`.

- Build it once at startup (`main.py` lifespan)
- `get_provider` reuses `_instances` across requests
- Every current `LLMProviderFactory(db, settings)` call site takes the shared factory
- Provider/model writes call `cleanup_all()` and `NOTIFY '*'`
- The factory reads credentials from `UserSearchConfigStore` when the user config is already loaded. It does not open a new provider SELECT on a warm search

Invalidate on these endpoints:

- `PUT/POST/DELETE /api/users/{user_id}/pipelines...` and `.../default`
- `PUT/POST/DELETE /api/users/{user_id}/llm-parameters...` and `.../default`
- `PUT/POST/DELETE /api/users/{user_id}/prompt-templates...` and `.../default`
- `PUT /api/users/{user_id}/preferred/{provider_id}`
- `PUT /api/users/{user_id}/llm-providers/{provider_id}`
- `PUT /api/llm-providers/{provider_id}` and `PUT /api/llm-providers/models/{model_id}`

---

## Numbered steps — search after

1. `AuthenticationMiddleware._handle_jwt_token` → `verify_jwt_token`. Sets `request.state.user`. **0 SQL**.
2. `require_authenticated_user` reads the UUID from the JWT. **0 SQL**.
3. `require_collection_access_for_search` runs the combined SQL above. **1 SQL**.
4. `UserSearchConfigStore.get(user_id)` — warm **0 SQL**, cold **1 SQL**.
5. `search()` copies scalars, `db.rollback()`, `SearchPipeline.run`.
6. `PipelineResolutionStage` reads `context.config.pipeline_id`. **0 SQL**.
7. `RetrievalStage` → `retrieve_documents_by_id` uses `context.vector_db_name`. **0 SQL**. Milvus is not Postgres.
8. `generate_document_metadata` uses `context.files` if the auth query loaded them; otherwise **1** `files` SELECT.
9. `GenerationStage` uses the stored template, params, and the process-level factory. **0 SQL**.

## Numbered steps — chat after

1. JWT middleware. **0 SQL**.
2. `require_owned_session` runs the session+history SQL. **1 SQL**.
3. Combined collection membership SQL. **1 SQL**.
4. `UserSearchConfigStore.get(user_id)`. Warm **0**.
5. `complete_qa_pairs` is already in the session query. **0** extra.
6. `SearchPipeline.run` as search. **≤ 1** files SQL if needed.
7. `save_turn` one multi-row `INSERT`. No `refresh`. `expire_on_commit=False` on the request session. **1 SQL**.

---

## Service architecture

Verified against constructors on this branch. Counts **10 / 17** are JWT search/chat after #1018. Current `main` JWT is **16 / 33**.

### BEFORE — corrections

The draft diagram was wrong in these places:

1. The search router does **not** call `SearchService` directly. `get_search_pipeline` builds `SearchService`, then `SearchPipeline`. The auth gate builds `CollectionService` in `core/dependencies.py`.
2. `CollectionService` also builds `FileManagementService`, `UserProviderService`, and `LLMModelService`.
3. `PipelineService` also builds `FileManagementService`.
4. `SearchService` also builds `ChainOfThoughtService`, `TokenTrackingService`, and `UserService`. Fast search may skip CoT.
5. `SearchService` can build a new `LLMProviderFactory` on the CoT path (`search_service.py:179`), not only `QuestionService` and `PipelineService`.
6. `LLMProviderFactory(` also appears in podcast, entity extraction, summarization, embeddings, `doc_utils`, and `main.py`.

```mermaid
flowchart TB
  R["search_router"] --> GATE["require_collection_access_for_search"]
  GATE --> CDEP["CollectionService from dependencies"]
  R --> PIPE["get_search_pipeline"]
  PIPE --> S["SearchService"]
  S --> C1["CollectionService"]
  S --> P["PipelineService"]
  S --> F1["FileManagementService"]
  S --> LP1["LLMProviderService"]
  S --> COT["ChainOfThoughtService"]
  S --> TT["TokenTrackingService"]
  S --> US["UserService"]
  C1 --> UC["UserCollectionService"]
  C1 --> F2["FileManagementService"]
  C1 --> UP["UserProviderService"]
  C1 --> PT1["PromptTemplateService"]
  C1 --> LPa["LLMParametersService"]
  C1 --> Q["QuestionService"]
  C1 --> LM1["LLMModelService"]
  P --> C2["CollectionService again"]
  P --> LPb["LLMParametersService again"]
  P --> PT2["PromptTemplateService again"]
  P --> LP2["LLMProviderService again"]
  P --> F3["FileManagementService again"]
  Q --> FX1["new LLMProviderFactory"]
  P --> FX2["new LLMProviderFactory"]
  S --> FX3["new LLMProviderFactory on CoT path"]
  CDEP --> DB[("Postgres")]
  C1 --> DB
  C2 --> DB
  P --> DB
  F1 --> DB
  LP1 --> DB
  LP2 --> DB
  LPa --> DB
  LPb --> DB
  PT1 --> DB
  PT2 --> DB
  UC --> DB
```

JWT search after #1018: **10** SQL. Chat: **17**.

### AFTER

```mermaid
flowchart TB
  subgraph PROC["Built once at startup"]
    CS["UserSearchConfigStore"]
    FX["LLMProviderFactory one"]
  end
  subgraph REQ["Per request in core/dependencies.py"]
    AUTH["JWT decode 0 SQL"] --> GATE["1 SQL collection plus membership"]
    GATE --> CTX["RequestContext"]
    CS -->|"warm 0 SQL"| CTX
  end
  CTX --> SP["SearchPipeline.run"]
  SP --> RET["Retrieve Milvus 0 SQL"]
  SP --> GEN["Generate"]
  FX --> GEN
  SP --> SAVE["Chat only 1 multi-row INSERT"]
  W["Settings write"] -->|"Postgres NOTIFY"| CS
  W --> FX
```

`core/dependencies.py` is the only composition root. No allowlist. The AST rule covers every `backend/rag_solution/services/` module, including ones outside the four parent PRs (`QuestionService`, `UserService`, `ChainOfThoughtService`, and the rest). Those constructors must also stop, or the composition test stays red.

## Before vs after

```mermaid
flowchart TB
  subgraph BEFORE["Before — JWT search, 10 SQL after #1018"]
    B1["JWT decode"] --> B2["collection JOIN files/members"]
    B2 --> B3["membership SELECT"]
    B3 --> B4["pipeline SELECT"]
    B4 --> B5["LLM params SELECT"]
    B5 --> B6["users SELECT selectin"]
    B6 --> B7["provider SELECT"]
    B7 --> B8["models SELECT"]
    B8 --> B9["RAG template SELECT"]
    B9 --> B10["collections SELECT again"]
    B10 --> B11["files SELECT again"]
  end

  subgraph AFTER["After — JWT search, ≤ 2 SQL warm"]
    A1["JWT decode"] --> A2["1 combined collection+membership"]
    A2 --> A3["config cache hit: 0 SQL"]
    A3 --> A4["retrieve using vector_db_name scalar"]
    A4 --> A5["≤ 1 files SELECT"]
  end
```

```mermaid
flowchart TB
  subgraph CHATB["Before — JWT chat, 17 SQL after #1018"]
    C1["session SELECT"] --> C2["membership SELECT"]
    C2 --> C3["history SELECT"]
    C3 --> C4["collection JOIN"]
    C4 --> C5["search config + re-reads"]
    C5 --> C6["INSERT + refresh × 2"]
    C6 --> C7["expire_on_commit reload"]
  end

  subgraph CHATA["After — JWT chat, ≤ 4 SQL warm"]
    D1["1 session+history SELECT"] --> D2["1 collection+membership SELECT"]
    D2 --> D3["search path ≤ 2, cache 0"]
    D3 --> D4["1 multi-row INSERT"]
  end
```

---

## Follow-up implementation PRs (atomic, in order)

Deltas assume #1018 is merged and auth is JWT. If #1018 is still open, land it first.

| # | PR | What changes | Search Δ | Chat Δ | After |
|---|---|---|---|---|---|
| 1 | Drop templates check in `get_or_create_user` | `UserService.get_or_create_user` stops calling `get_user_templates` on every SKIP_AUTH request | JWT **0** / SKIP_AUTH **−1** | JWT **0** / SKIP_AUTH **−1** | JWT still 10 / 17 |
| 2 | Remove `LLMParameters.user` selectin | `lazy="select"` (or noload) on `backend/rag_solution/models/llm_parameters.py` | **−1** | **−1** | 9 / 16 |
| 3 | Skip refresh after insert / `expire_on_commit` | `_flush_message` drops `refresh`; request session uses `expire_on_commit=False` | **0** | **−3** | 9 / 13 |
| 4 | Process-level per-user config store | Add `UserSearchConfigStore` + LISTEN/NOTIFY. **Delete** `ConfigCache` and its unit tests. Settings writes invalidate | warm **−5** (pipeline, params, provider, models, template) | warm **−5** | 4 / 8 |
| 5 | Process-level `LLMProviderFactory` | One factory for the process. Replace the 10 fresh `LLMProviderFactory(...)` sites. Provider writes call `cleanup_all()` | **0** on #1018 warm JWT (factory already reused inside one `PipelineService`). **−2** on current `main` JWT search (second provider-by-name + models). Cold init no longer re-reads | same | 4 / 8 warm |
| 6a | Search stops constructing services | `SearchService` receives FileManagement, Collection, Pipeline, LLMProvider, ChainOfThought, TokenTracking, User. `core/dependencies.py` builds them | **0** | **0** | 4 / 8 |
| 6b | Collection stops constructing services | `CollectionService` receives its 7 collaborators | **0** | **0** | 4 / 8 |
| 6c | Pipeline stops constructing services | `PipelineService` receives its 5 collaborators | **0** | **0** | 4 / 8 |
| 6d | Conversation stops constructing services | `ConversationService` receives its 5 collaborators | **0** | **0** | 4 / 8 |
| 7 | Request context | Combined auth SQL; pass scalars; one files read; chat session+history in one query; one multi-row INSERT | **−2** | **−4** | **2 / 4** |
| 8 | Delete dead services | Remove `output_validator_service` and `user_collection_interaction_service` (no production callers) | **0** | **0** | **2 / 4** |

PR 4 cold miss is **+1** SQL versus warm, not +5. The miss loads the joined config once.

PR 1 is still worth doing: SKIP_AUTH and mock-user paths call `get_or_create_user` today.

PRs 6a–6d change wiring only. Query count stays 4 / 8. They still come before request context: a nested `CollectionService()` or `PipelineService()` would ignore the injected store and context, and keep doing its own lookups.

Do not combine these PRs. Each one removes the matching xfail or lowers the counted budget.

Architecture tests:

- `tests/unit/architecture/test_service_composition.py` — item 6
- `tests/unit/architecture/test_provider_factory.py` — item 5
- `tests/unit/architecture/test_config_store.py` — item 4 (`ConfigCache` gone)
- `tests/unit/architecture/test_dead_services.py` — item 8
- `tests/integration/spec/test_request_query_architecture.py` — items 4, 5, 7 runtime checks on Postgres

Wiring and dead-code PRs keep the same counted SQL budget.

---

## Out of scope

- Implementing the store, factory, composition root, context, dead-service deletion, or ORM changes
- Changing retrieval quality, prompts, or model providers
- Counting Milvus / HTTP / embedding calls as SQL
- SKIP_AUTH as the production budget path
