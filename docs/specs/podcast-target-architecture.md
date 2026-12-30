# Podcast generation — target architecture and acceptance contract (draft)

**Status:** Proposed for review; no production edits.  
**Baseline:** RAG Modulo main [3646d15](https://github.com/manavgup/rag_modulo/tree/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35), inspected 2026-12-30.  
**Recommended destination:** `docs/specs/podcast-target-architecture.md` in a separate spec-only PR.

## 1. Goal and boundary

A collection-grounded, two-speaker audio overview that produces a trustworthy script, a playable audio file and a synchronized transcript with evidence. Generate the text and audio independently; repeat audio rendering without repeating retrieval or LLM generation. Use the existing authenticated collection/retrieval primitives from the search target architecture; do not create another RAG stack, rely on the old answer-generating search call, or modify the conversation implementation in this PR. No agents or interactive question injection are needed to make a reliable podcast.

## 2. Current flow (observed code, not live end-to-end proof)

```mermaid
flowchart TD
 A["React PodcastGenerationModal<br/>collection / topic / duration / voices"] --> B["POST /api/podcasts/generate<br/>JWT user ID"]
 B --> C["PodcastService • validate files + concurrency<br/>DB QUEUED / FastAPI BackgroundTasks"]
 C --> D["SearchService.search<br/>resolve, rewrite, retrieve, rerank, reason, answer"]
 D --> E["Discard answer; flatten returned chunks as Document N"]
 E --> F["LLM prompt • whole episode<br/>150 words/min • two attempts"]
 F --> G["Enhanced parser: five fallback formats<br/>heuristic quality score"]
 G --> H["Second parser: HOST/EXPERT turns<br/>estimated chapters (150 wpm)"]
 H --> I["Per-turn private provider method<br/>OpenAI / ElevenLabs / Ollama"]
 I --> J["Pydub: sequential segments + 500ms pauses<br/>whole audio assembled in memory"]
 J --> K["Local filesystem audio • PostgreSQL metadata"]
 K --> L["GET status • range/audio • transcript • React player"]
 B -. script-only endpoint .-> E
 M["POST /script-to-audio"] --> H
```

Existing docs: [feature overview](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/docs/features/podcast-generation.md), [multi-provider guide](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/docs/features/podcast-multi-provider-audio.md), ADRs [001 retrieval](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/docs/architecture/adr/001-podcast-content-retrieval-strategy.md), [002 TTS](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/docs/architecture/adr/002-audio-generation-provider-selection.md), [003 jobs](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/docs/architecture/adr/003-podcast-background-task-processing.md), [004 storage](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/docs/architecture/adr/004-podcast-audio-storage-strategy.md). They are useful history, not a complete executable contract. Issue [#893](https://github.com/manavgup/rag_modulo/issues/893) overlaps retrieval migration; [#240](https://github.com/manavgup/rag_modulo/issues/240) and [#241](https://github.com/manavgup/rag_modulo/issues/241) include future interactive/agentic ideas. Do not introduce those into the first stable slice.

## 3. Findings and proof

| Priority | Current implementation | Evidence |
|---|---|---|
| P0 | Voice selectors and both generation schemas allow only six OpenAI IDs or UUIDs, not native local voices. | Executed Pydantic request validation: alloy accepted; voice_1, af_heart and Ryan rejected. [Schema](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/schemas/podcast_schema.py#L250-L270) |
| P0 | Existing Ollama adapter treats the standard /api/generate text endpoint as TTS, expects hex audio in JSON and sends format=wav. | Controlled HTTP response with response text + done:true: adapter raised "No audio data in Ollama response." Standard [Ollama API](https://docs.ollama.com/api/generate) documents text and JSON/schema format. [Adapter](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/generation/audio/ollama_audio.py#L246-L279) |
| P0 | ElevenLabs key and Ollama model not typed Settings fields; env-only injection does not configure them in controlled test. | With synthetic environment values and no dotenv file, key not loaded, factory rejected missing key; model None. Not a claim about a previously deployed instance. [Factory](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/generation/audio/factory.py#L117-L163) |
| P0 | Audio-only path checks collection existence, not requester membership or quota. Normal search validates access later, after job creation; audio-only path skips search. | Real service method with controlled private collection belonging to a different user returned QUEUED, created one record and scheduled one task, without ownership lookup. No real other-user data accessed. [Service](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L1460-L1506) |
| P0 | Grounding lost: chunk text flattened, citations/page metadata dropped, content logged, no validated per-turn evidence IDs. | [Retrieval](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L532-L586); source review, not factual accuracy benchmark. |
| P1 | Duplicate generative pass + ineffective reranker disable; duration thresholds count chunks as documents, not coverage. | SearchService always adds generation; podcast discards answer. Executed _should_rerank with enable_reranking=False: returned True because actual override is disable_rerank. [Stage](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/pipeline/stages/reranking_stage.py#L119-L159) |
| P1 | Whole-episode generation has no tokenizer-aware budget; 60 min requests 9,000 words and up to 31,050 output tokens even before input. 200k cap not model-aware. | [Script generation](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L609-L621) and [token calculation](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L701-L735). |
| P1 | Quality score is not a duration/grounding contract; retries return below-threshold best script. Parsing twice makes it possible to speak reasoning artifacts. | Controlled three HOST/EXPERT pairs: 27 words / 750 target, score 0.70, acceptable=True, 8.4s estimated speech excluding pauses. Direct second parser appended unfinished thinking marker to Expert text. [Scorer](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/utils/podcast_script_parser.py#L326-L368), [retry fallback](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L748-L826). |
| P1 | In-process job not durable, session tied to request; synchronous generate_text and time.sleep in async path; per-turn progress advertised but never advanced. Segment retries restart from scratch. | [Background task](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L269-L295), [per-turn render](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L947-L1123). |
| P1 | Storage configuration advertises S3/MinIO but only local implemented; serving bypasses storage adapter, script-to-audio cleanup always says audio_stored=False. Estimated chapter times do not match actual rendering or inserted silence. | [Storage selection](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L230-L240), [serve route](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/router/podcast_router.py#L524-L644), [cleanup](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L1594-L1613). |
| P2 | Voice cloning route is a placeholder: updates PROCESSING then FAILED rather than calling TTS clone. Preview and final synthesis use different routing; UI question injection references absent route. | [VoiceService](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/voice_service.py#L247-L287), [preview](https://github.com/manavgup/rag_modulo/blob/3646d15a1ad7b4bc5b05add81e5c1df2c8848a35/backend/rag_solution/services/podcast_service.py#L1290-L1317). |

## 4. Target architecture

```mermaid
flowchart TD
 U["Podcast UI: topic / collection / duration / two available voices"] --> A["Authenticated thin API: collection ACL, validated request, quota"]
 A --> J["Durable PodcastJob (Postgres) / bounded worker"]
 J --> P["Outline + bounded evidence retrieval<br/>shared search retrieval primitive, Milvus"]
 P --> E["Evidence snapshot: stable source IDs, pages, chunks, quotes"]
 E --> S["Script generator: one bounded call per chapter<br/>provider-native typed JSON where supported"]
 S --> V["Validate turns, references, budget, completeness"]
 V -->|valid| R["Persist immutable script version and evidence manifest"]
 V -->|invalid or no evidence| X["Explicit failed / insufficient evidence"]
 R --> T["TTS adapter: list voices, synthesize turn → PCM/WAV"]
 T --> K["Local Kokoro / Qwen3-TTS service<br/>optional explicitly selected hosted provider"]
 K --> W["Checkpoint each validated turn / actual duration"]
 W --> M["Ordered assembly, silence, normalization, encode once"]
 M --> O["Publish verified audio + transcript + measured chapters"]
 O --> UI["Authorized playback / seek / download / citations"]
 R -. edit or revoice without another LLM call .-> T
```

The script is a first-class data product. Evidence, script, voice/model profile and render are separate versioned artifacts. For each factual statement, retain source IDs; never pronounce citation IDs or internal reasoning. The transcript and chapter UI link to evidence. Edited text is distinguishable as user-provided and must not inherit unsupported system-generated citations. No raw model thinking. No LLM hallucination fallbacks or silent external provider fallback.

### Interfaces (proposed, not existing API)

- `CreatePodcastRequest(collection_id, topic, target_minutes, language, host_voice_ref, expert_voice_ref, format)`; authenticated user from dependency. Validate both endpoint permission and worker re-entry.
- `EvidenceChunk(source_id, collection_id, document_id, chunk_id, page, text, content_hash)`; use existing indexing metadata. Build a deterministic bounded evidence list; dedup and balance source coverage. Do not fabricate page metadata.
- `PodcastScript(version, chapters[{title, turns[{turn_id, speaker, spoken_text, evidence_ids}]}], evidence_snapshot_id, generation_profile)`; strictly validate schema/length/evidence before render. For ordinary 5 min target 750 words ±15% as a preliminary guide, adjusted for actual measured rate. Longer episodes planned in bounded chapters. If insufficient evidence, return honest failure or explicitly approved shorter preview, not a five-minute badge.
- `VoiceRef(provider, model, voice_id, language)`; catalog from configured server, no OpenAI-only allowlist. Persist exact model/voice/parameters used. Voice cloning out of scope v1 (later explicit consent, local encrypted references, deletion).
- `AudioProvider.list_voices()` and `synthesize_turn(text, voice_ref, options) -> AudioArtifact`; bytes/stream in documented PCM/WAV, format/sample rate/channel metadata. Retries limited to transient errors. Store checkpoints keyed by script version + turn + provider/model/voice settings hash; no silent content/provider substitution.
- `PodcastJob`: queued → retrieving → scripting → script_ready → rendering → assembling → completed; failed/cancelled explicit. Store completed/total turns and last heartbeat. Worker claims with lease, uses its own short-lived DB sessions; restart resumes completed turns. Local filesystem using atomic temp-file promote initially; add existing RustFS S3-compatible adapter only when multiple replicas/remote storage needed. Ownership enforced on audio download regardless of storage type.

## 5. Local model recommendation

**Dev and CI:** Kokoro-82M (Apache-2.0 weights), two presets (e.g. af_heart and am_michael, confirm catalog at pinned revision), dedicated CPU service, no network dependency at synthesis time. Use a pinned model/voice release and processor, explicit sample rate (official examples 24kHz). The compact model is a good starting point for CPU-only Codespaces and low-cost cloud VMs. Benchmark first; no proven RAG Modulo latency or intelligibility claim.

**Higher-quality optional profile:** Qwen3-TTS-12Hz-1.7B-CustomVoice (Apache-2.0 model card) for preset voices and style control, or 0.6B as an intermediate candidate. Use its supported service/API; measure CPU vs GPU memory and real-time factor rather than assuming the existing Qwen text-generation container handles speech. Qwen3-1.7B text generation, Qwen3-Embedding-0.6B and Qwen3-TTS are three distinct models.

**Challenger:** Chatterbox Nano 110M English, expressive tags, CPU inference (publisher claims ~3× real-time on 8 cores; not verified here); benchmark with same scripts. MIT repository/license; verify pinned weight terms. No need to replace Kokoro until quality/cost data justify it. Avoid using removed upstream VibeVoice long-form code as default: Microsoft's currently available repo explicitly notes removal of the original TTS code.

Primary references: [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M), [Kokoro inference](https://github.com/hexgrad/kokoro), [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS), [1.7B model card](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice), [Chatterbox](https://github.com/resemble-ai/chatterbox), [VibeVoice](https://github.com/microsoft/VibeVoice). Local service generates speech only. Hosted ElevenLabs can remain explicit opt-in for compatible existing voices; never send RAG content to it automatically. Remove obsolete WatsonX TTS settings as part of #919 or a narrowly coordinated cleanup, not unrelated IBM open-source tools.

## 6. Behavioral acceptance tests, not source inspection

| ID | Execute | Required observable result |
|---|---|---|
| P01 | Real authenticated HTTP create and script-to-audio; wrong owner, spoofed user ID, valid user, revoked permission during queued job | Unauthorized requests create zero records/tasks and no provider call; owner succeeds. |
| P02 | Fake retrieval adapter with known distinct chunks from two documents and one foreign chunk | Requested collection only; dedup; correct sources/pages; no unused answer generation; included chunk IDs exactly match provider-bound evidence. |
| P03 | Capture actual assembled inputs with model context cap; overflow and no-fit cases | Prompt + reserved output fits; no silent truncation or unsupported generation; no provider call on no-fit. |
| P04 | Known 27-word six-turn response for 5-minute target; malformed JSON, unfinished thinking, unknown citation, empty speaker, injected instructions in evidence | Rejected with explicit reason; no TTS or completed state. Strict XFAIL only on precise contract assertion until implementation. |
| P05 | Valid script with two distinct voices; render edited same script version again using controlled model/TTS | Ordered exact spoken text, two voices; no citation markers/reasoning in TTS; no additional script-generation call on revoice. |
| P06 | Real local engine smoke with two catalog voices and 6 short positive turns, offline after prefetch | Both distinct voices produce decodable non-silent PCM; no outbound calls; model hash, timing, duration, sample rates recorded. Human listen/ASR transcript spot-check for skipped or hallucinated words. |
| P07 | GPU/CPU worker failure on middle turn, process restart, retry, duplicate enqueue, cancel | Durable job, resumes completed turns, no duplicate published audio, progress accurate, final order correct; failure never marked complete. |
| P08 | Actual assembly with deterministic known WAV durations and 500ms silences; decode final MP3/WAV and seek | Chapter/turn timestamps from decoded audio within defined tolerance (≤100ms); metadata duration equals observed duration, valid ranges, output format correct. |
| P09 | Fail storage or final DB commit, restart/reconcile, delete | No completed row without validated artifact; temp/orphan cleanup, owner-only bytes and metadata. |
| P10 | Browser fresh collection containing full IBM/RBC reports; generate a 5-min episode from chosen collection | Authenticated UI creates job, visibly progresses, script covers known facts, clickable correct year/page evidence, two distinct voices, real playback and seek, transcript, download. Evidence locker with screenshots, logs, hashes, timing. |
| P11 | 15-minute follow-up benchmark after P10 passes | Same quality gates; report peak RSS, CPU/GPU, input/output tokens, retrieval/LLM/TTS/mix wall time, RTF, actual duration, word coverage and citations. |

Keep normal CI minimum passing tests, coverage and security gates. No broad xfail that hides import errors; no fake audio presented as real model output. Deterministic adapter tests in CI, separate real-model smoke with pinned assets, then full live E2E; report any skipped real verification. For runtime upgrade, benchmark same script/voice across providers, not changing text between provider comparisons.

## 7. Atomic implementation sequence

1. **Spec + behavioral tests only**: add exact contract IDs P01–P11, no source-grep tests; strict known failures only, keep regular regression gate. Align with #893 and search split, do not alter ongoing search implementation independently.
2. **Authorization and local speech vertical slice**: shared ACL on full/script/audio entry points and worker; typed provider config; implement a local speech adapter with real preset catalog and typed voices. Six-turn real audible local smoke + UI preview. Leave hosted providers explicit, no fallback.
3. **Grounded script**: reuse shared retrieve-only API; evidence snapshot + structured chapter/turn generation, tokenizer budget, cite verification. Retire second parser and the prompt/reasoning/heuristic quality fallbacks only after new contract passes. Existing user-edit workflows preserved via strict parsing/import at boundary. No duplicate LLM answer.
4. **Durability and audio integrity**: bounded worker + checkpoints, measured timestamps, atomic publication, cleanup and streaming through storage abstraction. Prefer existing PostgreSQL; no new broker until justified. Local persistent storage until multi-replica requirement justifies RustFS.
5. **End-to-end acceptance**: run full five-minute IBM or RBC documentary podcast on actual app with two local voices and verified citations. Show real UI screenshots plus audio playback, transcript, evidence and timings. Then enable longer durations one at a time. Optional production Qwen3-TTS only after comparison.

Not in scope: live interruptible Q&A, agent teams, music, cloning, style microservices, separate RAG/vector stack, or broad frontend rewrite. Keep existing player, collection selection, permission boundaries and storage infrastructure; remove dead paths only with behavior tests.

**Review limits:** Read-only repository audit and controlled boundary probes executed on the baseline. No real ElevenLabs or local-model audio was generated; no external service requests, paid resources, actual cross-user access, app deployment, code changes or PR merges during this review.

## 8. Documentation ownership and synchronization

The spec describes the intended architectural and behavioral contract, including acceptance criteria and deferred capability. Feature documentation describes **shipped** behavior, API examples, prerequisites, configured defaults and troubleshooting. Do not advertise planned functions as live.

- Each implementation PR names its spec requirement IDs, executes the corresponding behavior tests, and updates affected feature documentation and configuration examples in the same PR.
- `docs/features/podcast-generation.md` and `docs/features/podcast-multi-provider-audio.md` should link back to this authoritative spec rather than duplicate architectural diagrams, schemas or provider policies. After each slice, document only the behavior that is actually verified; refresh feature overview, user-facing examples and "supported providers" when code changes.
- Historical ADRs remain records of past decisions. Add a superseding decision if a decision changes rather than rewriting history. Add or remove a supported setting only when the real Settings model and runtime behavior are tested.
- Definition of done: current feature docs match the verified endpoints, available voices, settings, supported formats and status transitions. Keep evidence in CI artifacts; no screenshots/benchmarks claiming real audio until an actual model has produced it.
