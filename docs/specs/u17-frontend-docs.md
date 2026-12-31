# U17: frontend docs match the running app

Issue: [#904](https://github.com/manavgup/rag_modulo/issues/904)

## What is wrong

`frontend/README.md` and `frontend/CLAUDE.md` still describe Carbon, Vite, and folders that the app does not use.

## Target

```mermaid
flowchart LR
  DEV["npm start / npm run dev"] --> CRA["Create React App · react-scripts"]
  CRA --> UI["React 18 + Tailwind + Heroicons"]
  UI --> API["apiClient → FastAPI"]
```

## Steps

1. Rewrite `frontend/README.md` for the current Lightweight UI.
2. Rewrite `frontend/CLAUDE.md` for CRA, Tailwind, REST chat.
3. Keep commands that CI actually runs: `npm ci`, `npm run test:ci`, `npm run build`.

## Components

- Stack: React 18, Create React App (`react-scripts`), Tailwind, Heroicons, axios, React Query, Playwright.
- Chat: `LightweightSearchInterface` → `POST /api/conversations/{id}/messages`.
- Docs files: `frontend/README.md`, `frontend/CLAUDE.md`.

## Acceptance

- Docs name Create React App and Tailwind.
- Docs do not claim Vite or Carbon as the current stack.
- Jest reads both files and checks those facts.
