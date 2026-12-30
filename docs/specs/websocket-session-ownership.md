# WebSocket session ownership (chat)

Status: **acceptance contract** for `/ws` `chat_message`.

## Problem

`websocket_endpoint` authenticates the connecting user, then forwards `chat_message` to `_process_chat_message` without that user id. `ConversationService.process_user_message` loads the session by id and runs search as the **session owner**. Any authenticated client that knows a `session_id` can chat in it.

HTTP `POST /api/conversations/{session_id}/messages` already refuses non-owners via `conversation_service.get_session(session_id, user_id)` before processing.

## Rule

Before any `processing` ack, LLM/retrieval call, or message row write:

1. Resolve the authenticated WebSocket user id.
2. Verify session ownership with the same check as HTTP (`get_session(session_id, user_id)`).
3. Non-owner and unknown session: same `error` frame (no existence leak), no `processing`, no pipeline, no rows.
4. Owner: existing chat path continues (UI on main still uses `/ws`).

`ping` and other non-chat message types are out of scope unless they touch session data the same way.

## Acceptance

See `tests/unit/spec/test_websocket_session_ownership.py`.
