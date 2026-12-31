# Structured output — removal plan

Status: **partially implemented**. New answers use `sources` + inline `[S#]` citations. Leftover structured-output provider methods and schemas may still exist ([#931](https://github.com/manavgup/rag_modulo/issues/931)).  
**Decision:** remove structured LLM output mode. Evidence uses #906 **`sources`** + **`chunk_provenance`** from **`assemble_generation_prompt` selected chunks** only ([#885](https://github.com/manavgup/rag_modulo/pull/885), #906 §10 source viewer).

## Replacement

- No `structured_output_enabled`, no `StructuredAnswer` on new responses, no `CitationsAccordion`.
- **`SourcesAccordion`** / future **highlighted source viewer** (#906 §10) show retrieval evidence.
- **Inline citations** in the plain `answer`: **`assign_source_ids`** on prompt-selected sources, then **`validate_inline_citations(answer, sources)`** (`backend/rag_solution/search/inline_citations.py`) sets **`SourceItem.cited`** and strips invalid `[Sx]` markers. No parallel claim-level JSON schema ([#906](https://github.com/manavgup/rag_modulo/pull/906) §6).

## Legacy messages

On **read**, **ignore** `structured_answer` / nested citation JSON in message metadata — do not hydrate UI from it. Full transcript text remains in message `content`.

## Dependents to remove (verified)

**Schemas:** `structured_output_schema.py`; drop `SearchOutput.structured_answer`; trim `conversation_schema` config docs; remove `PromptTemplateType.STRUCTURED_OUTPUT`.

**Services:** legacy `GenerationStage` structured branch; `search_context.structured_answer`; `output_validator_service.py`; orchestrator `structured_output_enabled` key.

**Providers:** `generate_structured_output` on `base`, `openai`, `anthropic` (not WatsonX — already retired).

**Frontend:** toggle + `CitationsAccordion` (+ tests); `structured_*` on `apiClient` / `websocketClient`; `MessageMetadataFooter` citations chip.

**Tests/docs:** `test_structured_output_schema.py`, `test_structured_output_usage.py`, `test_output_validator_service.py`, structured cases in `test_generation_stage.py`, `TESTING_STRUCTURED_OUTPUT.md`, `docs/api/conversation_config_metadata.md` structured sections.

## Implementation PR order

| # | PR | Rule |
|---|-----|------|
| 1 | **Legacy read** — `toChatMessage` ignores structured metadata | Tests first |
| 2 | Stop honoring `structured_output_enabled` on new pipeline | UI toggle off |
| 3 | Delete schemas/providers/validator | Module removal tests |
| 4 | Frontend + docs cleanup | Each PR updates its tests |

## Acceptance tests

`tests/unit/spec/test_structured_output_removal.py` exercises the existing HTTP path with controlled provider responses and real persisted legacy messages. G02 prompt capture, selected-source provenance and inline citation contracts live in #906. Observed behavior failures use strict xfails restricted to dedicated contract errors.
