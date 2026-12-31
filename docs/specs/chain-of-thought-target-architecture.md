# Model reasoning — fast / deep (target)

Status: **not fully implemented**. Optional thinking is deferred ([#930](https://github.com/manavgup/rag_modulo/issues/930)). Multi-call CoT is off the active `SearchPipeline` path; leftover CoT files may still exist.  
Uses #906 names: **`GenerationMode`**, **`ModelProfile.thinking_budget_tokens`**, **`assemble_generation_prompt`**, **`GenerateStage`** only — **no** `ReasoningStage` or multi-call CoT services.

```mermaid
flowchart TD
  REQ["PipelineRequest.generation_mode"]
  FAST["fast: one completion"]
  DEEP["deep: provider native thinking"]
  ADP["Provider adapter normalizes response"]
  ANS["SearchResponse.answer"]

  REQ -->|fast default| FAST --> ADP --> ANS
  REQ -->|deep| DEEP --> ADP
```

## Behavior

| Mode | When | LLM |
|------|------|-----|
| **`GenerationMode.fast`** | Default every request | One completion via `assemble_generation_prompt` |
| **`GenerationMode.deep`** | Client/profile requests deep | Same single call; adapter enables **`thinking_budget_tokens`** when `ModelProfile.supports_thinking` |

- **Unsupported deep:** if `generation_mode == deep` and `not profile.supports_thinking` → **HTTP 422** with explicit error (no silent fallback to fast). `ModelProfile` stays valid (`thinking_budget_tokens=0` when `supports_thinking=False`).
- **Budget:** `thinking_budget_tokens` reserved inside `ModelProfile.context_tokens` before history and whole chunks (#906 §5).
- **No raw thinking** in `answer`, conversation rows, routine logs, or UI.
- **No** `thinking_summary` or truncated thinking paste. Optional short evidence-backed **`rationale`** on `SearchResponse` — future; not required for v1.
- **Parse fallback** (only if provider returns combined text): unclosed/truncated **`<think>…</think>`** → **generation error**, never copy into `answer`. Do not support legacy `<thinking>` in target code.

## Provider adapter (sketch)

**File:** `backend/rag_solution/generation/reasoning_adapter.py`

```python
class ReasoningAdapter:
    def supports_deep(self, profile: ModelProfile) -> bool: ...

    def build_request_options(
        self, profile: ModelProfile, mode: GenerationMode
    ) -> dict[str, object]: ...

    def extract_answer(
        self, raw: ProviderCompletion, profile: ModelProfile, mode: GenerationMode
    ) -> str:
        """Prefer native reasoning/answer fields; else strict tag parse."""
```

### Local Qwen3 (llama.cpp **b13735**, cloud E2E)

- Today: generation-server often runs with thinking disabled globally.
- **Target deep (per request):** confirm on pinned **b13735** whether the OpenAI-compatible chat API accepts **`chat_template_kwargs.enable_thinking: true`** (or equivalent body field) on each completion request, and whether responses expose a separate **`reasoning_content`** (or native thinking channel) distinct from visible `content`. Adapter maps `GenerationMode.deep` to that knob; **`extract_answer`** reads native fields first.
- **Verification required (blocked on b13735 server):** run fast vs deep on a fixed eval set — accuracy, latency, total tokens — before enabling `supports_thinking=True` in `ModelProfile` for Qwen3.

### OpenAI / Anthropic

- Map `deep` + `thinking_budget_tokens` to native reasoning APIs / extended-thinking parameters when `supports_thinking(model_id)`.
- No **WatsonX** in target set ([#919](https://github.com/manavgup/rag_modulo/issues/919)/[#922](https://github.com/manavgup/rag_modulo/issues/922)).

## Remove legacy multi-call CoT

Delete (inventory): `cot_detection.py`, `ReasoningStage`, `ChainOfThoughtService`, `QuestionDecomposer`, `AnswerSynthesizer`, `SourceAttributionService`, `chain_of_thought_schema.py`, `ChainOfThoughtAccordion`, orchestrator `cot_*` metadata, `cot_output` on new responses, related tests/docs under `docs/features/chain-of-thought/`.

**Legacy read:** stored `cot_output` may exist; **ignore** on load (no accordion). Do not error.

## Acceptance tests

`tests/unit/spec/test_chain_of_thought_target_architecture.py` invokes the real HTTP/service path for default fast mode and checks provider-native reasoning never appears in responses, persistence or routine logs. Other R01/R02 contracts are in #906. Xfails are restricted to observed dedicated contract errors; live provider/model capability remains a deployment acceptance test.
