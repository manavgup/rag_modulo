# Invariant Counterexample Fixes (pinned review `620103d0`)

Regression coverage lives in:

- `tests/unit/search/test_invariant_regressions.py`
- `tests/unit/repository/test_complete_qa_pairs_newest_first.py`
- `tests/unit/router/test_websocket_chat_retired.py`
- `tests/unit/router/test_inv16_17_txn_before_llm_http.py`
- `frontend/src/components/search/__tests__/sourceViewerCoords.test.ts`

| ID | Verdict (review) | Fix | Owning slice | Result |
|---|---|---|---|---|
| **INV-01** | REFUTED | `ModelProfile.validate_budget` rejects non-positive `context_tokens` and negative budgets | 2a model-profile | Fixed + regression |
| **INV-07** | REFUTED | Filter empty/`None` chunks once; build `sources` and `[S#]` prompt from the same list | 2b prompt-assembly | Fixed + regression |
| **INV-08** | REFUTED | History truncate budgets against formatted `User:` / `Assistant:` wrappers | 3a history-slice | Fixed + regression |
| **INV-09** | REFUTED | `complete_qa_pairs_newest_first` loads newest messages (`ORDER BY created_at DESC`) | 3a history-slice | Fixed + regression |
| **INV-10/11** | REFUTED | `validate_inline_citations` repeats removal until stable | 2d inline-citations | Fixed + regression |
| **INV-13** | REFUTED | Simple scan for orphan `</think>`, nested blocks, trailing unclosed | 2b / generation thinking | Fixed + regression |
| **INV-14** | REFUTED (CRITICAL) | Retire `/ws` `chat_message` (REST-only since 3f); ping/health remain | 2e auth-boundary / WS | Fixed + regression |
| **INV-16/17** | REFUTED | Load config/templates, then `db.rollback()` before LLM; HTTP test with real `PipelineService` on shared session | 2f search-pipeline / chat | Fixed + regression |
| **INV-18b** | REFUTED (related) | Strip thinking channels from rewritten retrieval queries | 3b follow-up rewrite | Fixed + regression |
| **INV-19** | REFUTED | No `TypeError` fallback; `GenerationStage` uses `cfg.profile` via `SearchContext.model_profile`; providers accept `request_options` | 2f / providers | Fixed + regression |
| **INV-20** | REFUTED (pathological) | **Note only:** `MAX_CHUNK_SIZE` is 300–512 tokens. A real chunk at that size does not carry hundreds of Docling provenance rows. Overflow requires ~600 fabricated locations, not a plausible 512-token chunk. No codec change. | 6a chunk-location | Noted — no code change |
| **INV-21** | REFUTED | `bboxToOverlayRect` converts TOPLEFT → bottom-left user space with page height before pdf.js | 6c source PDF viewer | Fixed + regression |
| **INV-15b TOCTOU** | UNDECIDED | Skipped per request (auth window across `db.rollback()` → LLM → `save_turn`) | — | Skipped |

## INV-20 detail

`encode_chunk_location` has no length guard. The counterexample builds 600 locations (~>65KB). Production HybridChunker targets `MAX_CHUNK_SIZE` 300 (config default) / 512 (cloud-e2e). Docling typically emits a handful of provenance spans per chunk. Guarding or truncating JSON would be speculative without a real overflowing chunk; revisit if ingestion ever attaches unbounded location lists.
