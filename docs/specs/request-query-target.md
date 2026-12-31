# Request SQL budget (target)

Status: **spec only**. Do not implement in this PR.  
Acceptance: `tests/integration/spec/test_request_query_target.py`.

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

## Target budget

**Search (warm cache):**

1. One combined collection + membership query.
2. At most one `files` query for source names / metadata.

Config comes from the per-user cache: **0** SQL.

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

- Key: `user_id`
- Warm hit: return the object, 0 SQL
- Miss: **one** SQL that joins default pipeline, provider, models, default LLM parameters, and RAG template; store; return
- Write path: update DB, drop local key, `NOTIFY`
- Shared provider/model write: `NOTIFY` `'*'`, every worker clears the dict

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
4. `UserSearchConfigCache.get(user_id)` — warm **0 SQL**, cold **1 SQL**.
5. `search()` copies scalars, `db.rollback()`, `SearchPipeline.run`.
6. `PipelineResolutionStage` reads `context.config.pipeline_id`. **0 SQL**.
7. `RetrievalStage` → `retrieve_documents_by_id` uses `context.vector_db_name`. **0 SQL**. Milvus is not Postgres.
8. `generate_document_metadata` uses `context.files` if the auth query loaded them; otherwise **1** `files` SELECT.
9. `GenerationStage` uses cached template, params, provider, models. **0 SQL**.

## Numbered steps — chat after

1. JWT middleware. **0 SQL**.
2. `require_owned_session` runs the session+history SQL. **1 SQL**.
3. Combined collection membership SQL. **1 SQL**.
4. Cache get. Warm **0**.
5. `complete_qa_pairs` is already in the session query. **0** extra.
6. `SearchPipeline.run` as search. **≤ 1** files SQL if needed.
7. `save_turn` one multi-row `INSERT`. No `refresh`. `expire_on_commit=False` on the request session. **1 SQL**.

---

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
| 4 | Per-user config cache | `UserSearchConfigCache` + LISTEN/NOTIFY; settings writes invalidate | warm **−5** (pipeline, params, provider, models, template) | warm **−5** | 4 / 8 |
| 5 | Request context | Combined auth SQL; pass scalars; one files read; chat session+history in one query; one multi-row INSERT | **−2** | **−4** | **2 / 4** |

PR 4 cold miss is **+1** SQL versus warm, not +5. The miss loads the joined config once.

PR 1 is still worth doing: SKIP_AUTH and mock-user paths call `get_or_create_user` today.

Do not combine these PRs. Each one removes the matching xfail or lowers the counted budget in `test_request_query_target.py`.

---

## Out of scope

- Implementing the cache, context, or ORM changes
- Changing retrieval quality, prompts, or model providers
- Counting Milvus / HTTP / embedding calls as SQL
- SKIP_AUTH as the production budget path
