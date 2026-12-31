# RAG Modulo frontend

React 18 UI for collections, search, conversations, podcasts, and settings.

## Stack

- React 18
- Carbon Design System
- Create React App (`react-scripts`)
- REST API client in `src/services/apiClient.ts`

Search is REST-only:

- `POST /api/conversations/{id}/messages`
- `POST /api/search`

## Develop

From the repo root:

```bash
make local-dev-frontend
```

Or:

```bash
cd frontend
npm install
npm run dev
```

App: http://localhost:3000

## Build and test

```bash
npm run build
npm test
```
