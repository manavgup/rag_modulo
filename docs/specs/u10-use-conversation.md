# U10: extract useConversation

Issue: [#897](https://github.com/manavgup/rag_modulo/issues/897)

## What is wrong

`LightweightSearchInterface` owns session load, URL sync, send, and history in the page component.

## Target

```mermaid
flowchart LR
  PAGE["LightweightSearchInterface"] --> HOOK["useConversation"]
  HOOK --> HIST["GET /api/conversations/{id}/messages"]
  HOOK --> SEND["POST /api/conversations/{id}/messages"]
  HOOK --> URL["?session= URL sync"]
  SEND --> MAP["toChatMessage"]
```

## Steps

1. Add `frontend/src/features/search/useConversation.ts`.
2. Move session loading, URL sync, send, and history into that hook.
3. Keep chat UI behavior the same.

## Components

- `useConversation`
- `apiClient.getConversation`, `getConversationMessages`, `createConversation`, `sendConversationMessage`
- `toChatMessage`

## Acceptance

- Hook is exported from `features/search`.
- Search page uses the hook.
- Live chat still sends through REST and reloads history from `?session=`.
- Jest covers the hook. Playwright chats on the running app.
