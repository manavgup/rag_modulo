# Conversation architecture (target)

Status: **spec only** ([#930](https://github.com/manavgup/rag_modulo/issues/930) companion to [#906](https://github.com/manavgup/rag_modulo/pull/906)).

Normative types and stages live in **`docs/specs/search-target-architecture.md`**: `ModelProfile`, `GenerationMode`, `select_qa_pairs_for_history`, `assemble_generation_prompt`, `SearchResponse`, `save_turn`.

## Role

Conversation **persists sessions and turns** and calls **`SearchPipeline.run`** — same pipeline as `POST /api/search`.

## Chat path (summary)

1. `require_owned_session` (user + session + **collection** access).
2. `post_message` loads `history_pairs` = `complete_qa_pairs_newest_first(session_id)`; **read transaction ends before** retrieval/LLM.
3. `SearchPipeline.run` with **`message.generation_mode`** (default **`GenerationMode.fast`**; deep only when client requests it — see [chain-of-thought-target-architecture.md](./chain-of-thought-target-architecture.md)).
4. **`save_turn`**: one DB transaction (user + assistant + `SearchResponse` metadata). No idempotency key in v1. **Deferred before production:** duplicate submits, concurrent sends, idempotency.
5. `toChatMessage` for UI.

**Follow-up:** per #906 — skip rewrite on first turn; later turns use **one model rewrite** for retrieval only. Rewrite prompt uses prior **user** turns only (no assistant answers — figures leak into retrieval queries). Generation still uses original user text + `select_qa_pairs_for_history`. Clarification is normal answer text.

**Stateless:** `POST /api/search` runs the pipeline and **never** calls `save_turn`. Request body includes **`generation_mode`** like chat.

```mermaid
flowchart TD
  CHAT["POST .../messages"]
  AUTH["require_owned_session"]
  HIST["complete_qa_pairs_newest_first\nread txn ends"]
  RUN["SearchPipeline.run"]
  SAVE["save_turn"]
  MAP["toChatMessage"]
  CHAT --> AUTH --> HIST --> RUN --> SAVE --> MAP

  SEARCH["POST /api/search"]
  AUTH2["require_collection_access_for_search"]
  RUN2["SearchPipeline.run"]
  RET["SearchResponse only"]
  SEARCH --> AUTH2 --> RUN2 --> RET
```

## Combined pipeline (chat vs search)

Same stages through generation; persistence only on chat.

```mermaid
flowchart TD
  CHAT["Chat POST /messages"]
  SEARCH["Stateless POST /api/search"]
  AUTHC["require_owned_session + collection"]
  AUTHS["require_collection_access_for_search"]
  HIST["complete_qa_pairs_newest_first"]
  PIPE["SearchPipeline.run"]
  GEN["GenerateStage fast or deep"]
  RESP["SearchResponse"]
  SAVE["save_turn"]
  OUT["HTTP response"]

  CHAT --> AUTHC --> HIST --> PIPE
  SEARCH --> AUTHS --> PIPE
  PIPE --> GEN --> RESP
  RESP -->|chat| SAVE --> OUT
  RESP -->|search| OUT
```

## Acceptance tests

`tests/unit/spec/test_conversation_target_architecture.py` exercises real HTTP requests, persisted legacy history and mode rejection with controlled external adapters. Atomic rollback, multi-turn history and stateless no-write contracts live in #906. Existing behavior passes normally; observed gaps use strict xfails restricted to dedicated contract errors.
