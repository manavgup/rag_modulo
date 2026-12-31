# Dead code removal

Status: **spec only**. Do not delete in this PR.  
Inventory date: `main` at `08f3ff28`.  
Rule: one removal per later PR. Architecture test first (fails on `main`), then delete, then the test passes.

Out of scope: `services/config_cache.py` / `ConfigCache`. Epic [#1051](https://github.com/manavgup/rag_modulo/issues/1051) item 4 deletes it on another branch ([#1107](https://github.com/manavgup/rag_modulo/pull/1107)).

Chat stays a thin `/api/conversations` endpoint over `SearchPipeline`. No WatsonX. Agentic RAG (phase 3) is not approved, and live agent routes stay until a separate decision.

```mermaid
flowchart TD
  SPEC["This spec PR"]
  A["Dead services with no callers"]
  B["Unused UI / empty modules"]
  C["CLI conversations.py drop"]
  D["Legacy /api/chat router"]
  E["Unhook CoT from leftover SearchService.search"]
  F["Delete CoT modules"]
  G["WatsonX retirement, atomic slices"]
  SPEC --> A --> B --> C --> D --> E --> F --> G
```

Each later PR merges on `main` by itself unless the order column says otherwise.

---

## How dead is proved

A module is dead when **all** of these are true:

1. No production import from `backend/main.py`, routers, `core/dependencies.py`, other services, CLI entry, or frontend.
2. No router registration and no DI provider.
3. No config / env / Helm / Compose requirement that the running app reads for that module.
4. Remaining hits are tests, docs, or the module itself.

Grep roots: `backend/`, `frontend/src/`, `pyproject.toml`, `poetry.lock`, `docker-compose*.yml`, `deployment/`, `env.example`.

---

## Live path today

```mermaid
flowchart LR
  UI["React UI"] --> CONV["POST /api/conversations/.../messages"]
  UI --> SRCH["POST /api/search"]
  CONV --> PIPE["SearchPipeline"]
  SRCH --> PIPE
  PIPE --> STAGES["resolve, rewrite, retrieve, rerank, generate"]
```

`SearchPipeline._execute` does **not** add `ReasoningStage` or `QueryEnhancementStage` (`backend/rag_solution/search/pipeline.py` lines 112-120).

`POST /api/conversations/{id}/messages` uses `SearchPipeline`, not `ConversationService.process_user_message` (`conversation_router.py` lines 348-357).

---

## Candidates

### 1. `output_validator_service.py` — DEAD

| | |
|---|---|
| Lines | 263 |
| Proof | Only importer: `tests/unit/services/test_output_validator_service.py`. No DI, no router, no other backend import. Epic #1051 item 8 already names it. |
| Deletes | `backend/rag_solution/services/output_validator_service.py`, `tests/unit/services/test_output_validator_service.py` |
| Keep | `structured_output_schema.py` until a later structured-output PR. Providers still import it. |
| Test | `tests/unit/architecture/test_dead_output_validator.py`: file gone; no production file contains `output_validator_service` or `OutputValidatorService`. |
| Order | Independent. After this lands, split `test_dead_services.py` so the remaining service stays xfail. |

### 2. `user_collection_interaction_service.py` — DEAD

| | |
|---|---|
| Lines | 115 |
| Proof | Only importer: `tests/unit/services/test_user_collection_interaction_service.py`. Live membership is `user_collection_service.py` via `collection_router` and DI. |
| Deletes | service file + its unit test |
| Test | `test_dead_user_collection_interaction.py`: file gone; no production import of `UserCollectionInteractionService`. |
| Order | Independent of item 1. |

### 3. Unregistered CLI `commands/conversations.py` — DEAD as a shipped command

| | |
|---|---|
| Lines | 551 |
| Proof | `docs/specs/cli.md`: `rag-cli` does not register conversations. `cli/main.py` imports Auth, Collection, Config, Document, Health, Pipeline, Provider, Search, User. `cli/commands/__init__.py` does not export `ConversationCommands`. The file still calls `/api/chat/sessions` and the removed `/process` route. |
| Deletes | `backend/rag_solution/cli/commands/conversations.py`. Update `docs/cli/index.md` note. |
| Test | `test_cli_conversations_module_removed.py`: file gone; `rag-cli --help` has no conversations command. |
| Order | **Before** chat_router deletion. Drop the file. Do not repoint: the CLI spec says conversations are not a `rag-cli` command. Open PR [#1105](https://github.com/manavgup/rag_modulo/pull/1105) records the same fact. |

Issue [#1019](https://github.com/manavgup/rag_modulo/issues/1019) asked to drop or repoint this caller so chat_router removal does not break a shipped command. Dropping is the spec-aligned choice.

### 4. Legacy `chat_router.py` — DEPRECATED, still registered

| | |
|---|---|
| Lines | 456 |
| Proof | Frontend `apiClient.ts` uses `/api/conversations` only. Router is still in `backend/main.py` lines 36 and 250. Tests and manual scripts still call `/api/chat`. |
| Deletes | `chat_router.py`, registration in `main.py`, `backend/tests/api/test_chat_router_tdd.py`, e2e/manual tests that only hit `/api/chat`. Point remaining tests at `/api/conversations`. |
| Keep | `conversation_service.py` and `conversation_summarization_service.py`. `conversation_router.py` still injects both. |
| Test | `test_chat_router_removed.py`: `main.py` does not import `chat_router`; `GET /api/chat/sessions` is 404. |
| Order | After item 3. Touches `main.py`. [#1107](https://github.com/manavgup/rag_modulo/pull/1107) also edits `main.py`. Rebase if that PR lands first. |

### 5. `ChainOfThoughtAccordion.tsx` — DEAD UI

| | |
|---|---|
| Lines | 114 |
| Proof | Repo grep finds the component only in its own file. Search UI does not import it. `websocketClient.ts` still types `cot_output`; that type cleanup is a later CoT PR. |
| Deletes | `frontend/src/components/search/ChainOfThoughtAccordion.tsx` |
| Test | `test_cot_accordion_removed.py` or a frontend unit test: file gone; no `frontend/src` import of `ChainOfThoughtAccordion`. |
| Order | Independent. |

### 6. Empty `rag_solution/config/` — DEAD

| | |
|---|---|
| Lines | 0 + empty `__init__.py` |
| Proof | No import of `rag_solution.config`. Settings live in `backend/core/config.py`. `rag_solution/core/config.py` re-exports `DeviceFlowConfig` and **has** test callers — keep that file. |
| Deletes | `backend/rag_solution/config/config.py`, `backend/rag_solution/config/__init__.py` |
| Test | package directory gone; importing `rag_solution.config` fails. |
| Order | Independent. |

### 7. `vectordbs/utils/watsonx_refactored.py` — DEAD

| | |
|---|---|
| Lines | 311 |
| Proof | Only importer: `tests/unit/services/test_watsonx.py`. Production chunking and evals import `vectordbs.utils.watsonx`, not the refactored module. |
| Deletes | `watsonx_refactored.py` and the refactored cases in `test_watsonx.py` |
| Test | file gone; no import of `watsonx_refactored`. |
| Order | Independent. Can land before full WatsonX retirement. |

### 8. `evaluation/` package — DEAD production path, WatsonX-tied

| | |
|---|---|
| Files | `evaluator.py` 288, `llm_as_judge_evals.py`, `metrics.py`, `prompts.py` |
| Proof | No import of `rag_solution.evaluation` outside that package. `llm_as_judge_evals.py` imports `ibm_watsonx_ai` and `vectordbs.utils.watsonx`. `tests/unit/services/test_evaluation.py` does not import the package. |
| Deletes | the four evaluation modules. Keep `tests/unit/schemas/test_evaluator.py` only if it does not import them (it currently asserts dict shapes). |
| Test | package gone; no production import of `RAGEvaluator`. |
| Order | Before or with WatsonX utils deletion. Independent of HTTP search. |

### 9. Leftover CoT / old search stages — OFF the HTTP path, still imported

These are **not** free deletes. `SearchService.search` still builds the old 6-stage executor (`search_service.py` lines 543, 645-654). HTTP search uses `SearchPipeline`, but tests and `evaluation/evaluator.py` still call `SearchService.search`.

| Module | Lines | Production importers |
|---|---|---|
| `chain_of_thought_service.py` | 610 | `SearchService`, `ConversationService` lazy props |
| `question_decomposer.py` | 162 | `ChainOfThoughtService` |
| `answer_synthesizer.py` | 165 | `ChainOfThoughtService` |
| `source_attribution_service.py` | 274 | `ChainOfThoughtService` |
| `reasoning_stage.py` | 157 | `SearchService._search_with_pipeline` |
| `query_enhancement_stage.py` | 167 | `SearchService._search_with_pipeline` |
| `cot_detection.py` | 84 | `SearchService`, `ReasoningStage` |
| `chain_of_thought_schema.py` | 270 | CoT services, `SearchService` |

Required order:

1. Point leftover `SearchService.search` callers at `SearchPipeline`, or delete `search()` if tests move.
2. Remove CoT lazy wiring from `SearchService` and `ConversationService`.
3. Delete CoT modules, stages, schema, and their tests, one cluster per PR.

Do **not** delete `SearchService` itself. `get_search_pipeline` constructs it, and `SearchPipeline` calls `build_output_from_context`.

Architecture tests after each slice: named module missing; `SearchPipeline` source does not mention `ReasoningStage` / `ChainOfThought`.

`conversation_service.process_user_message` is **not** dead: WebSocket comment says it is the WS entry, and integration tests call it. It now runs `SearchPipeline`. Leave the method. Drop only unused CoT helpers on that class after proving no caller.

### 10. WatsonX — WIRED, owner-retired

WatsonX is **not** unused. It is still a registered provider. Owner rule: no WatsonX anywhere. Issue [#919](https://github.com/manavgup/rag_modulo/issues/919).

**PR [#922](https://github.com/manavgup/rag_modulo/pull/922): supersede, do not reuse.** It is one 197-file change (+1247 / −5404). This round wants atomic PRs. #922 also lacked real UI screenshots. Later atomic PRs should close #919 when the last WatsonX slice lands. Do not merge #922 as-is.

Live WatsonX wiring on `main`:

| Site | Proof |
|---|---|
| `generation/providers/watsonx.py` (922 lines) | `providers/__init__.py` imports and registers `WatsonXLLM` |
| `pyproject.toml` / `poetry.lock` | `ibm-watsonx-ai>=1.1.22` |
| `core/config.py` | `LLM_PROVIDER` default `"watsonx"`; `WATSONX_*` fields; TTS aliases |
| `health_router.py` | imports `ibm_watsonx_ai`; `/api/health` reports `watsonx` |
| `system_initialization_service.py` | seeds `watsonx` provider and models |
| `vectordbs/utils/watsonx.py` | `chunking.py` imports `get_tokenization` |
| `doc_utils.py` | `factory.get_provider("watsonx")` |
| Frontend | `LightweightSystemConfiguration.tsx` option `IBM WatsonX`; profile mock provider; help text |
| Helm / Compose / `env.example` | `WATSONX_APIKEY`, `WATSONX_URL`, `WATSONX_INSTANCE_ID` |

Atomic WatsonX slices (each its own PR):

| Slice | Deletes / changes | Must keep working |
|---|---|---|
| W1 | Frontend WatsonX option, keys, help, profile mock | Settings page still lists OpenAI / Anthropic |
| W2 | Health check WatsonX branch; health JSON has no `watsonx` | `/api/health` still returns vectordb + datastore |
| W3 | Default `LLM_PROVIDER` away from watsonx; seed path uses local OpenAI-compatible / existing Qwen profile | Startup without WatsonX credentials |
| W4 | Unregister and delete `watsonx.py`; stop importing it in `providers/__init__.py` | OpenAI and Anthropic still register |
| W5 | `vectordbs/utils/watsonx.py` after chunking uses a non-WatsonX tokenizer | Ingest still chunks with the default sentence strategy |
| W6 | Drop `ibm-watsonx-ai` from `pyproject.toml` and regenerate `poetry.lock` | Frozen install |
| W7 | Helm, Compose, `env.example`, CI env `WATSONX_*` | Local stack still starts |
| W8 | Remaining docs mentions that present WatsonX as supported | Historical archive may keep old text |

Existing WatsonX DB rows: fail with a clear reconfigure message. Do not delete user vectors. Do not silently switch embedding model or dimensions.

Architecture test after W4–W6: no production file imports `ibm_watsonx_ai` or `WatsonXLLM`; settings UI source has no `watsonx` option.

Overlap: W3/W4 touch provider factory and settings. Avoid `llm_parameters_service.py`, `pipeline_service.py`, `prompt_template_service.py`, `user_service.py`, `search/pipeline.py` — [#1107](https://github.com/manavgup/rag_modulo/pull/1107) edits those.

### 11. `llm_provider_router.py` — UNREGISTERED, overlap

| | |
|---|---|
| Lines | 168 |
| Proof | `main.py` does not include it. User provider routes live under `user_router` → `user_routes/provider_routes.py`. Grep finds no `include_router` of `llm_provider_router`. |
| Blocker | [#1107](https://github.com/manavgup/rag_modulo/pull/1107) edits this file. **Do not delete it in this round** until #1107 merges or rebases. |

---

## Looked dead, has a caller — do not delete

| Item | Caller |
|---|---|
| `agent_router.py`, `agent_service.py`, `/agents` UI | `main.py` registers the router. `App.tsx` route `/agents`. Sidebar and dashboard link there. Phase 3 is unapproved; the code is still live. |
| `conversation_service.py` | `conversation_router.py` Depends on it for session CRUD, export, suggestions. |
| `conversation_summarization_service.py` | `conversation_router.py` summary / context routes. |
| `SearchService` | `get_search_pipeline` and `build_output_from_context`. Podcast retrieval builds `SearchPipeline` from it. |
| `mcp_router` / `mcp_gateway_client.py` | Registered in `main.py`. |
| `config_cache.py` | No production caller, but epic #1051 item 4 owns deletion. |
| `rag_solution/core/config.py` | Device-flow tests import `DeviceFlowConfig`. |
| Structured-output provider methods | OpenAI / Anthropic still define `generate_structured_output`. Separate from this inventory's first deletes. |
| `QueryEnhancementStage` | Still constructed by `SearchService.search`. HTTP path uses `FollowUpRewriteStage` instead. |

---

## Overlap with other work

| Other work | Files to avoid |
|---|---|
| #1051 item 4 / PR #1107 | `config_cache.py`, `user_search_config_store.py`, `llm_parameters_service.py`, `llm_provider_service.py`, `pipeline_service.py`, `prompt_template_service.py`, `user_service.py`, `search/pipeline.py`, `providers/base.py`, `llm_provider_router.py`, `main.py` |
| Coverage PRs #1053–#1106 | CLI tests. Item 3 deletes `conversations.py`; #1105 only records that the command is unregistered. |

If #1107 merges first, rebase chat_router and WatsonX PRs that touch `main.py` or provider factory files.

---

## Architecture test pattern

Each removal PR adds one unit test under `tests/unit/architecture/`:

```python
def test_example_module_removed() -> None:
    assert not PATH.exists()
    # scan backend/ and frontend/src for the old import / route / setting
```

On `main` before the delete, the test fails. After the delete, it passes. Do not xfail a test that this round is supposed to turn green, except the existing combined `test_dead_services_deleted` until both dead services are gone.

Existing `tests/unit/architecture/test_dead_services.py` stays the epic #1051 item 8 gate.

---

## Evidence each removal PR must carry

- Fail-first architecture test output, then pass.
- Full unit suite.
- Real stack: backend, Postgres, vector DB, frontend.
- Chromium screenshots, no mocks: login, search, chat follow-up, collection/document upload, provider settings with **no WatsonX option** (required on WatsonX UI slices; other slices still capture settings).
- All 8 required checks green. DCO sign-off.

---

## Merge order

1. This spec.
2. Items 1, 2, 5, 6, 7 — independent of each other.
3. Item 3 (drop CLI conversations module).
4. Item 4 (chat_router), after item 3.
5. Item 8 (evaluation package).
6. Item 9 slices, in the order listed there.
7. WatsonX W1–W8, W1 first so settings screenshots can show no WatsonX option.
8. Item 11 only after #1107 is resolved.

Items 1–2 also satisfy #1051 item 8. They do not wait for items 4–7 of that epic.
