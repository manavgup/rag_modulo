# U13: split profile tabs into modules

Issue: [#900](https://github.com/manavgup/rag_modulo/issues/900)

## What is wrong

`LightweightUserProfile.tsx` holds every tab and modal in one 1600-line file.

## Target

```mermaid
flowchart TB
  PAGE["LightweightUserProfile"] --> P["ProfileTab"]
  PAGE --> R["PreferencesTab"]
  PAGE --> A["AIPreferencesTab"]
  PAGE --> S["SecurityTab"]
  A --> M["Provider / parameters / templates / pipeline modals"]
  S --> PM["Password modal"]
```

## Steps

1. Move shared types to `profileTypes.ts`.
2. Put each tab in its own module.
3. Keep parent state and handlers; tabs render only.

## Components

- `frontend/src/components/profile/LightweightUserProfile.tsx`
- `ProfileTab.tsx`, `PreferencesTab.tsx`, `AIPreferencesTab.tsx`, `SecurityTab.tsx`

## Acceptance

- Each tab lives in its own file.
- Profile page still switches tabs in the running app.
- Jest imports the tab modules.
