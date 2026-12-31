# Conversation message metadata

Chat messages go to:

```http
POST /api/conversations/{session_id}/messages
```

```json
{
  "content": "And the year before?"
}
```

The handler loads history, runs `SearchPipeline`, and saves the turn.

Legacy flags such as `cot_enabled` and `structured_output_enabled` are not part of the current search path. `SearchPipeline` sets `cot_enabled` false and uses inline `[S#]` citations.

Optional `generation_mode` may be `fast` (default) or `deep`. Deep mode returns HTTP 422 when the model profile does not support thinking. Optional thinking is deferred.
