# API examples

## Search

```bash
curl -X POST http://localhost:8000/api/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question":"What is this document about?","collection_id":"COLLECTION_ID"}'
```

## Chat

```bash
# Create a session
curl -X POST http://localhost:8000/api/conversations \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"collection_id":"COLLECTION_ID","session_name":"My chat"}'

# Ask a question
curl -X POST http://localhost:8000/api/conversations/SESSION_ID/messages \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"content":"What is this document about?"}'
```

Development with `SKIP_AUTH=true` can omit the bearer token.
