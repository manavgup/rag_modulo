# U14: stop fake save actions

Issue: [#901](https://github.com/manavgup/rag_modulo/issues/901)

## What is wrong

Profile and System Configuration show success toasts without writing to the backend. Reload restores the old values.

## Target

```mermaid
flowchart LR
  SAVE["Save click"] --> API{"Backend API exists?"}
  API -->|yes| PERSIST["Call API, then toast"]
  API -->|no| DISABLE["Disable control and label it"]
```

## Steps

1. Keep prompt template saves; they already call the API.
2. Disable profile, preference, password, 2FA, session, provider, parameter, and pipeline saves that have no working persist path.
3. Disable System Configuration save and connection test; label the page as not connected.
4. Show the signed-in user instead of the John Doe mock name.

## Components

- `LightweightUserProfile.tsx`
- `LightweightSystemConfiguration.tsx`
- Working API: prompt templates under `/api/users/{id}/prompt-templates`

## Acceptance

- No toast-only success without persistence.
- Disabled controls are labeled.
- Template save still works.
- Playwright: profile save is disabled; system save is disabled.
