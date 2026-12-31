# Simple search architecture (target)

Status: **implemented on current `main`**, with leftovers noted in the deletions table. Optional thinking and WatsonX removal are still open.  
Goal: one configurable RAG pipeline, thin HTTP layer, auth in dependencies, **ModelProfile**-driven prompt budgeting.

Replaces today's path:

`conversation_router` → ownership check in handler →  
`MessageProcessingOrchestrator` → `ConversationContextService` →  
`SearchService` (6 stages + flags in `config_metadata`).

Phase 1 on `main` already removed duplicate routes, enrichers, and dead `ConversationService` code. This spec finishes simplification. Companion specs on [#932](https://github.com/manavgup/rag_modulo/pull/932) extend conversation, thinking, and structured-output removal ([#930](https://github.com/manavgup/rag_modulo/issues/930), [#931](https://github.com/manavgup/rag_modulo/issues/931)); they must use the names below.

```mermaid
flowchart TB
  CHAT["POST /conversations/{id}/messages"] --> AUTH["require_owned_session"]
  AUTH --> READ["Load session + history\nend read transaction"]
  READ --> PIPE["SearchPipeline.run"]
  PIPE --> FU["FollowUpRewriteStage\noptional"]
  FU --> RET["RetrieveStage"]
  RET --> RER["RerankStage\noptional"]
  RER --> GEN["GenerateStage\nassemble_generation_prompt · LLM · validate_inline_citations"]
  GEN --> SAVE["save_turn"]
  SAVE --> RCHAT["ConversationMessageResponse"]

  SRCH["POST /api/search"] --> AUTH2["require_collection_access_for_search"]
  AUTH2 --> PIPE2["SearchPipeline.run"]
  PIPE2 --> FU2["FollowUpRewriteStage\noptional"]
  FU2 --> RET2["RetrieveStage"]
  RET2 --> RER2["RerankStage\noptional"]
  RER2 --> GEN2["GenerateStage"]
  GEN2 --> RSRCH["SearchResponse\nno save_turn"]

  classDef optional stroke-dasharray: 5 5
  class FU,RER,FU2,RER2 optional
```

_Dashed: optional rerank; follow-up rewrite skipped on first turn._

---

## End-to-end call chain

```
UI apiClient.sendConversationMessage
  → POST /api/conversations/{id}/messages
  → Depends: AuthenticatedUser, OwnedSession (includes collection access)
  → post_message() → SearchPipeline.run() → save_turn()
  → ConversationMessageResponse

UI apiClient.search
  → POST /api/search
  → Depends: AuthenticatedUser, collection from body via require_collection_access
  → post_search() → SearchPipeline.run() only (no conversation writes)
  → SearchResponse
```

---

## 1. Auth — one boundary per request

**File:** `backend/rag_solution/core/dependencies.py`

**Rule:** Each HTTP handler gets **one** dependency that finishes all authorization before handler code runs.

```python
@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: UUID4

async def require_authenticated_user(...) -> AuthenticatedUser: ...

async def require_owned_session(
    session_id: UUID4,
    user: AuthenticatedUser = Depends(require_authenticated_user),
    db: Session = Depends(get_db),
    collections: CollectionService = Depends(get_collection_service),
) -> ConversationSession:
    session = ConversationRepository(db).get_session_for_user(session_id, user.user_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    if not collections.user_can_query(user.user_id, session.collection_id):
        raise HTTPException(403, "No access to collection")
    return session

async def require_collection_access_for_search(
    body: StatelessSearchInput,
    user: AuthenticatedUser = Depends(require_authenticated_user),
    collections: CollectionService = Depends(get_collection_service),
) -> UUID4:
    """collection_id comes from the JSON body, not the path."""
    if not collections.user_can_query(user.user_id, body.collection_id):
        raise HTTPException(403, "No access to collection")
    return body.collection_id
```

No separate collection step on chat. Fail closed **before** retrieval or LLM.

---

## 2. Thin endpoints

**Chat** (`conversation_router.py`):

```python
@router.post("/{session_id}/messages", response_model=ConversationMessageResponse)
async def post_message(
    message: ConversationMessageInput,
    session: ConversationSession = Depends(require_owned_session),
    user: AuthenticatedUser = Depends(require_authenticated_user),
    pipeline: SearchPipeline = Depends(get_search_pipeline),
    repo: ConversationRepository = Depends(get_conversation_repository),
) -> ConversationMessageResponse:
    mode = message.generation_mode or GenerationMode.fast
    profile = ModelProfile.for_user_model(user.user_id, session.collection_id)
    if mode == GenerationMode.deep and not profile.supports_thinking:
        raise HTTPException(422, "Deep generation not supported for this model")
    cfg = RagPipelineConfig.from_profile(profile)
    history = repo.complete_qa_pairs_newest_first(session.id)
    # End read transaction before LLM (see §9).
    result = await pipeline.run(
        PipelineRequest(
            question=message.content,
            collection_id=session.collection_id,
            user_id=user.user_id,
            session_id=session.id,
            history_pairs=history,
            generation_mode=mode,
        ),
        cfg,
    )
    return repo.save_turn(session.id, user.user_id, message.content, result)
```

**Stateless** (`search_router.py`):

```python
@router.post("", response_model=SearchResponse)
async def post_search(
    body: StatelessSearchInput,
    user: AuthenticatedUser = Depends(require_authenticated_user),
    collection_id: UUID4 = Depends(require_collection_access_for_search),
    pipeline: SearchPipeline = Depends(get_search_pipeline),
) -> SearchResponse:
    mode = body.generation_mode or GenerationMode.fast
    profile = ModelProfile.for_user_model(user.user_id, collection_id)
    if mode == GenerationMode.deep and not profile.supports_thinking:
        raise HTTPException(422, "Deep generation not supported for this model")
    cfg = RagPipelineConfig.from_profile(profile)
    return await pipeline.run(
        PipelineRequest(
            question=body.question,
            collection_id=collection_id,
            user_id=user.user_id,
            generation_mode=mode,
        ),
        cfg,
    )
```

No `MessageProcessingOrchestrator`. **POST /api/search never writes conversation rows.**

**Production gap (documented):** duplicate submits and concurrent message sends are **deferred**; must be addressed before production traffic (no idempotency key in v1).

---

## 3. ModelProfile and prompt budget

**New file:** `backend/rag_solution/search/model_profile.py`

```python
class GenerationMode(str, Enum):
    fast = "fast"
    deep = "deep"  # uses thinking_budget_tokens when profile.supports_thinking

class ModelProfile(BaseModel):
    model_id: str
    tokenizer_name: str  # HuggingFace id or on-disk path (cloud-e2e: /models/tokenizer)
    context_tokens: int
    answer_tokens: int
    history_tokens: int
    supports_thinking: bool = False
    thinking_budget_tokens: int = 0

    def validate_budget(self) -> None:
        fixed = self.answer_tokens + self.thinking_budget_tokens + self.history_tokens
        if fixed >= self.context_tokens:
            raise ConfigurationError("ModelProfile leaves no room for document chunks")
        if self.thinking_budget_tokens > 0 and not self.supports_thinking:
            raise ConfigurationError("thinking_budget_tokens requires supports_thinking")
```

Loaded once per request (`ModelProfile.for_user_model`). **Replaces** using `Settings.max_context_length` / pipeline `max_context_length` on the search path.

### What `MAX_CONTEXT_LENGTH=4096` limits today (audit)

| Consumer | Behavior |
|----------|----------|
| `Settings.max_context_length` | Env default **2048**; **cloud-e2e sets 4096** on the backend container. |
| `PipelineService.initialize_user_pipeline` | Copies value into DB `pipeline.max_context_length` at signup. |
| `QuestionService` | `available = max_context_length - max_new_tokens` when suggesting questions from collection text. |
| `PromptTemplateService` | Optional per-template `max_context_length` truncates chunk strings by **character count**, not tokenizer. |
| **RAG generation path** | `GenerationStage` → `_format_context` does **not** apply `MAX_CONTEXT_LENGTH`; chunk count is effectively retrieval/rerank + `GENERATION_TOP_K` (orchestrator limits display). |

**cloud-e2e mismatch:** `generation-server` llama.cpp runs `--ctx-size **16384**` (Qwen3-1.7B). Embedding server uses `--ctx-size 4096`. Backend `MAX_CONTEXT_LENGTH: 4096` does **not** configure the generation server; it only affects app-side settings above.

**Target:** For local Qwen3 generation, ship a default profile such as:

```python
QWEN3_LOCAL_E2E_PROFILE = ModelProfile(
    model_id="Qwen/Qwen3-1.7B",
    tokenizer_name="/models/tokenizer",
    context_tokens=16384,      # match generation-server --ctx-size (single source)
    answer_tokens=1024,
    history_tokens=2048,
    supports_thinking=False,     # server: --reasoning off, enable_thinking false (#930)
    thinking_budget_tokens=0,
)
```

Deprecate `MAX_CONTEXT_LENGTH` for search/generation budgeting once `ModelProfile` lands; keep env var only until callers migrate (question-gen, legacy templates).

---

## 4. History — `select_qa_pairs_for_history`

**New file:** `backend/rag_solution/search/conversation_history.py`

No turn-count caps (no 4/6/20). One knob: **`ModelProfile.history_tokens`**.

```python
def select_qa_pairs_for_history(
    pairs: list[QAPair],  # newest first, complete user+assistant rows from DB
    profile: ModelProfile,
    tokenizer: PreTrainedTokenizerBase,
) -> list[QAPair]:
    """Include newest complete Q/A pairs until history_tokens exhausted.
    If the newest pair alone exceeds the budget, include a truncated copy of that pair
    (tokenizer-accurate); do not skip it to pack older pairs."""
```

Persisted transcript stays complete in the DB; only the **prompt slice** is bounded.

---

## 5. Prompt assembly — `assemble_generation_prompt`

**New file:** `backend/rag_solution/search/prompt_assembly.py`

Count tokens with the **generation model's tokenizer** and the rendered chat template (system + history + question + chunk wrappers).

**Order (no fixed percentage splits):**

1. Reserve **`answer_tokens`** and, when `generation_mode == deep` and `supports_thinking`, **`thinking_budget_tokens`**.
2. Reserve **`history_tokens`** via `select_qa_pairs_for_history`.
3. Reserve fixed overhead (system prompt, user question, template literals) — token-counted.
4. Remaining budget → add **whole retrieved chunks** in relevance order until the next chunk would not fit. **Never** split a chunk for the prompt; drop lower-ranked chunks instead.
5. After assembly, **verify** token count of the final rendered prompt (model tokenizer + chat template) ≤ `context_tokens` minus reserved output/thinking.
6. **No LLM** when there is nothing to ground on: retrieval returned **no** chunks, **or** retrieval returned chunks but **none** fit the remaining budget → return the same explicit **no-evidence** answer with empty `sources` / `chunk_provenance` (see §7).

```python
@dataclass
class AssembledPrompt:
    prompt_text: str
    selected_chunks: list[QueryResult]
    history_included: list[QAPair]

def assemble_generation_prompt(
    *,
    profile: ModelProfile,
    tokenizer: PreTrainedTokenizerBase,
    template: PromptTemplateOutput,
    original_question: str,
    history_pairs: list[QAPair],
    candidate_chunks: list[QueryResult],
    generation_mode: GenerationMode,
) -> AssembledPrompt: ...
```

`sources` and `chunk_provenance` are built **only** from `selected_chunks` ([#885](https://github.com/manavgup/rag_modulo/pull/885)).

---

## 6. Inline citations (plain text)

Per response, assign each selected chunk a stable **`source_id`** (`"S1"`, `"S2"`, …) on `SourceItem`. The generation prompt instructs the model to cite with **`[S1]`** markers in plain text. No structured-output mode.

**File:** `backend/rag_solution/search/inline_citations.py`

```python
def assign_source_ids(sources: list[SourceItem]) -> list[SourceItem]:
    """Set source_id S1..Sn in prompt order."""

def validate_inline_citations(
    answer: str, sources: list[SourceItem]
) -> tuple[str, list[SourceItem]]:
    """Strip [Sx] markers that do not match a selected source; set SourceItem.cited=True when referenced."""
```

`GenerateStage` runs validation before building `SearchResponse`. UI: clicking `[S1]` or a source row opens that source in the highlighted viewer (stage 6).

---

## 7. Follow-up rewrite

**Stage:** `FollowUpRewriteStage`

- **First turn** (`history_pairs` empty): skip; retrieval question = user text.
- **Any later turn:** one **model** rewrite call (dedicated small prompt). No `looks_like_follow_up`, no `ConversationContextService` regex/pronoun rules.
- **Rewrite prompt history:** prior **user** turns only (entities / years). Do **not** paste assistant answers into the rewrite prompt — quoted table lines and figures (e.g. `Total revenue, 2025 = $ 67,535`) leak into small-model retrieval queries and produce answer-like rewrites such as `Total revenue, 2024 = $ 67,535`.
- **Rewrite output:** one standalone search **question** (no preamble, no answer text, no dollar amounts copied from history). Assistant answers still flow to **generation** via `select_qa_pairs_for_history`.
- **INV-18d (no echo):** the rewritten question must not be a copy of the Follow-up. Small models (e.g. Qwen3-1.7B) sometimes emit the Follow-up unchanged in ~6 tokens; the prompt includes a worked user-turn example, and if the cleaned model output still equals the Follow-up the stage makes **one** stricter retry. Log the raw rewrite prompt and raw model output at INFO for cloud diagnosis.
- **Retrieve** with `ctx.retrieval_question` (rewritten).
- **Generate** with **original** `request.question` + `select_qa_pairs_for_history` + chunks.
- Clarification is normal answer text from the model; no `needs_clarification` status field.

```mermaid
flowchart LR
  H["history_pairs"] --> U["user turns only"]
  U --> P["rewrite prompt"]
  P --> M["LLM rewrite"]
  M --> R["retrieval_question"]
  H --> G["select_qa_pairs_for_history"]
  G --> GEN["generation prompt"]
```

---

## 8. Pipeline stages

**Config** (`pipeline_config.py`):

```python
class RagPipelineConfig(BaseModel):
    profile: ModelProfile
    retrieve: RetrieveConfig = RetrieveConfig(top_k=40)
    rerank: RerankConfig | None = RerankConfig(enabled=True, top_k=8)
    generate: GenerateConfig = GenerateConfig(default_mode=GenerationMode.fast)
```

**GenerateStage:**

- `generation_mode` from request body (default **fast** on both chat and `/api/search`). **deep** enables thinking budget when `profile.supports_thinking`; otherwise **422** at the router.
- `assemble_generation_prompt` inside this stage; then one answer generation call; then `validate_inline_citations`.
- Strip internal thinking channels from stored/displayed `answer` (never persist raw thinking in messages).
- **[#931](https://github.com/manavgup/rag_modulo/issues/931):** remove legacy structured-output generation mode and toggles; unified `SearchResponse` only.
- **No WatsonX** in target provider set ([#919](https://github.com/manavgup/rag_modulo/issues/919)/[#922](https://github.com/manavgup/rag_modulo/issues/922)).

**Empty / errors (one behavior):** `NoEvidenceHandler` in `generate_stage.py` (or shared `pipeline/no_evidence.py`):

- Retrieved/reranked set empty → set explicit `no_evidence` answer template, `sources=[]`, `chunk_provenance=[]`, **skip LLM**.
- Milvus/provider failures → HTTP 5xx/4xx; **never** fabricate an answer or citations.

---

## 9. Atomic `save_turn` and read scope

Today `ConversationRepository.create_message()` calls **`db.commit()`** per row ([`conversation_repository.py`](https://github.com/manavgup/rag_modulo/blob/main/backend/rag_solution/repository/conversation_repository.py) ~384).

**Target:**

```python
def save_turn(self, session_id, user_id, user_text, result: SearchResponse) -> ConversationMessageResponse:
    with self.db.begin():
        user_msg = self._flush_message(session_id, USER, user_text, metadata=None)
        self._flush_message(session_id, ASSISTANT, result.answer, metadata=result.model_dump())
    # single commit when context exits
```

Extract `_flush_message` (add + flush, no commit) for use inside `save_turn`. No idempotency key in v1.

**Read scope:** `post_message` loads session and history inside a read-only DB scope and **ends that transaction before** `SearchPipeline.run()` (no DB transaction open during the LLM). `save_turn` opens its own `begin()` for the write.

---

## 10. Response schema

```python
class SourceItem(BaseModel):
    source_id: str  # S1, S2, …
    document_name: str
    excerpt: str
    page_number: int | None
    chunk_id: str
    document_id: UUID4
    score: float
    cited: bool = False

class SearchResponse(BaseModel):
    answer: str
    sources: list[SourceItem]
    chunk_provenance: list[ChunkProvenanceItem]
    rewritten_question: str | None = None
    generation_mode: GenerationMode = GenerationMode.fast
    execution_time: float | None = None
```

Ship **`toChatMessage`** in the **same PR** as this schema so the UI never breaks. `SourceItem` may later gain highlight fields (see §11).

---

## 11. Source viewer (later PRs — inventory)

**Goal:** click a source → open the file at the **page** with the chunk region highlighted (PDF).

| Topic | Today | Target (separate implementation PRs) |
|-------|-------|--------------------------------------|
| Docling ingest | Reads `prov.page_no` per doc item; stores `page_number = min(pages)` on chunk | Persist `page_numbers[]`, explore Docling bbox/char spans |
| Milvus metadata | `document_id`, `page_number`, `chunk_number`, text | Add optional `bbox` / `char_start`/`char_end` when available |
| Offsets | Docling sets `start_index=0`, `end_index=len(chunk)` (not doc-global) | Meaningful spans or bbox for highlight |
| Original files | `FILE_STORAGE_PATH/{user}/{collection}/{filename}`; not MinIO for uploads | Optional object storage; keep authorized download |
| Download API | `GET .../collections/{id}/files/{filename}/download` | Add `GET .../documents/{document_id}/content?page=` or signed URL |
| UI | `SourcesAccordion` expand-only; no PDF viewer | Viewer component + wire click handler |

No viewer work in #906; spec locks evidence fields to prompt-selected chunks only.

---

## 12. Frontend

Keep `apiClient.sendConversationMessage`. Add `toChatMessage.ts` (unified mapper). REST-only search (no WebSocket search fallback).

---

## 13. Deletions (after implementation)

| Remove | Notes |
|--------|-------|
| `MessageProcessingOrchestrator` on chat | |
| `ConversationContextService` rewrite/heuristics | Replaced by model rewrite + `select_qa_pairs_for_history` |
| `ChainOfThoughtService` / `ReasoningStage` | #930 moves thinking into GenerateStage |
| Structured output mode | #931 removal |
| WatsonX provider paths | Retired |

---

## Phase 2 issues (#889–#904) mapping

| Issue | Under this spec |
|-------|-----------------|
| **#889** | Unified `SearchResponse`; no extensions blob |
| **#890** | Richer source labels from chunk metadata |
| **#891–#892** | REST-only; no `/process` |
| **#893** | Shared `SearchPipeline` |
| **#895–#900** | `toChatMessage`, tests, EvidenceCard over `sources` |
| **#930** | Optional thinking in GenerateStage + `GenerationMode.deep` |
| **#931** | Remove structured output mode |

---

## Acceptance tests

Executable **Given / When / Then** contracts in `tests/unit/spec/test_search_simple_architecture.py` and `tests/unit/spec/test_search_atomicity_and_grounding.py` exercise existing HTTP/service paths, real SQLite transactions, and controlled external model/retrieval adapters. Existing passing behavior is a normal regression test; observed unmet contracts are strict `xfail` limited to dedicated assertion errors. Run with `--runxfail` for fail-first evidence. The controlled fixtures prove data flow, prompt evidence and persisted side effects, not live model quality; Stage 7 is still required. Adapt fixture wiring to the shared pipeline on cutover without weakening the assertions. Requirement IDs from architecture review:

| ID | Summary |
|----|---------|
| **C01** | First turn: answer + evidence; no rewrite call |
| **C02** | Follow-up: rewritten retrieval; original question in generation/history |
| **C03** | Multi-year comparison grounded in corpus (integration / live) |
| **C04** | Topic switch / ambiguity (model handles in answer; no cross-collection) |
| **C05** | History fits `history_tokens`; truncated newest pair if needed |
| **C06** | Atomic turn: no partial successful Q/A on failure; **deferred:** duplicate submit, concurrent sends, idempotency |
| **S01** | Auth + collection before retrieval/LLM |
| **R01** | Fast default; deep when supported |
| **R02** | No raw thinking in answer, storage, or routine logs |
| **G01** | No evidence → no LLM; distinct errors for real failures |
| **G02** | `sources` / `chunk_provenance` match prompt-selected whole chunks only |
| **G03** | Stateless search writes no conversation rows; legacy reads safe |

**Rule:** Each implementation PR removes the strict `xfail` on at least one test that failed for the right reason on the parent commit. Do not weaken existing tests or broaden skip/xfail allowlists to go green.

---

## Implementation sequence

Follow review stages. Merge **bottom-up** (each PR targets `main` or the previous stack member). #906 remains spec + acceptance scaffold only.

### Stage 0 — Specification (PR #906)

Normative target in this document; companion specs on #932 reference **`ModelProfile`**, **`select_qa_pairs_for_history`**, **`assemble_generation_prompt`**, **`GenerationMode`**.

| Delivers | Cases |
|----------|-------|
| Spec + diagram + source-viewer inventory | — |

### Stage 1 — Tests

| PR | Scope | Turns green (examples) |
|----|-------|-------------------------|
| **1** | Freeze executable HTTP, provider-bound prompt and SQLite rollback contracts; exact observed xfail keys only | New xfails documented (still xfail until code lands) |

| Delivers | Cases |
|----------|-------|
| Fail-first behavioral contracts | All IDs listed above |

### Stage 2 — Thin shared pipeline

Each PR is **atomic and independently mergeable**. Order below is **dependency-first** (consumers come after what they use).

| PR | Scope | Cases |
|----|-------|-------|
| **2a** | `ModelProfile`, `validate_budget`, `QWEN3_LOCAL_E2E_PROFILE`; profile load helper | **C05** |
| **2b** | `assemble_generation_prompt` (tokenizer, reserve answer/thinking/history, whole chunks, none-fit → no-evidence, verify final prompt tokens) | **C05**, **G01**, **G02** |
| **2c** | `SearchResponse` / `SourceItem` / `chunk_provenance` ([#885](https://github.com/manavgup/rag_modulo/pull/885)) **and** frontend `toChatMessage` + `apiClient` types **in the same PR** | **G02**, #889, #895 |
| **2d** | Inline citations: `assign_source_ids`, `validate_inline_citations`; prompt cites `[S1]`; `cited` flag | **G02** |
| **2e** | Auth: `require_owned_session` (+ collection) and `require_collection_access_for_search` (body `collection_id`) | **S01** |
| **2f** | `SearchPipeline` + retrieve → rerank → `GenerateStage` (no HTTP wire yet) | **G01**, **R01** |
| **2g** | Stateless `post_search` → pipeline (**after 2e + 2f**; never calls `save_turn`) | **G03**, **S01**, **R01** |

Evidence per PR: at least one behavioral xfail turns green; full regression suite stays green.

### Stage 3 — Conversation path

Dependency-first within stage 3.

| PR | Scope | Cases |
|----|-------|-------|
| **3a** | `select_qa_pairs_for_history` + `complete_qa_pairs_newest_first`; end read txn before pipeline | **C05** |
| **3b** | `FollowUpRewriteStage` (skip turn 1; one LLM rewrite when history) | **C01**, **C02** |
| **3d** | `save_turn` + `_flush_message`; single write transaction; rollback → **no** orphaned user row | **C06** (failure / no partial turn) |
| **3c** | Thin `post_message` → pipeline (**after 3d**); close read txn before LLM | **C01**, **S01** |
| **3e** | Integration: follow-up retrieval oracle (fixture corpus) | **C02**, **C03** (where fixture allows) |
| **3f** | REST-only search UI (remove WebSocket search fallback) | #891, **G03** (UI) |

**C06 deferred (do not block stack):** duplicate submission, concurrent message sends, idempotency keys, version ordering.

### Stage 4 — Native reasoning (issue #930)

| PR | Scope | Cases |
|----|-------|-------|
| **4a** | `GenerationMode.deep`; `thinking_budget_tokens` in prompt assembly; provider capability checks | **R01** |
| **4b** | Output normalization: strip thinking channels; safe malformed / incomplete handling | **R02** |

Verify pinned cloud-e2e Qwen server before enabling deep by default anywhere.

### Stage 5 — Cleanup

| PR | Scope | Cases |
|----|-------|-------|
| **5a** | Remove `MessageProcessingOrchestrator` / `ConversationContextService` from search paths | regression |
| **5b** | #931 remove structured-output generation mode | **G03** legacy writes |
| **5c** | Retire `/{session_id}/process` and CoT-only stages not used by target | #892 |
| **5d** | Caller inventory + delete dead code per §12 | regression |

### Stage 6 — Highlighted source viewer

Own stage; not part of thin pipeline. Atomic PRs:

| PR | Scope | Cases |
|----|-------|-------|
| **6a** | Ingest/store location fields (page list, bbox or spans from Docling where available) | enables UI |
| **6b** | Authorized `document_id` (+ optional `page`) fetch API | **S01** |
| **6c** | PDF (or file) viewer: open page, highlight chunk region; wire source click | UX acceptance |

Does not change **G02** evidence contract (still prompt-selected chunks).

### Stage 7 — Live acceptance

Full corpus, cloud-e2e Qwen/Milvus, browser proof: **C01–C03**, **G01–G02**, **R01** under pinned `context_tokens=16384` profile. Evidence locker (logs, citations, screenshots). No merge without owner authorization for paid runs.