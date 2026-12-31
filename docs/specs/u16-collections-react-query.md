# U16: collections page uses React Query

Issue: [#903](https://github.com/manavgup/rag_modulo/issues/903)

## What is wrong

Collections loads with `useEffect` + local state. User settings already use `useQuery`.

## Target

```mermaid
flowchart LR
  PAGE["LightweightCollections"] --> Q["useQuery collections"]
  Q --> API["apiClient.getCollections"]
  API --> LIST["GET /api/collections"]
  CREATE["Create modal"] --> CACHE["queryClient.setQueryData"]
```

## Steps

1. Replace the collections `useEffect` fetch with `useQuery`.
2. Keep the loading spinner and error notification.
3. After create, append the new collection in the query cache.

## Components

- `frontend/src/components/collections/LightweightCollections.tsx`
- `apiClient.getCollections`
- `GET /api/collections`

## Acceptance

- Collections page still lists live collections from the backend.
- Source uses `useQuery`.
- Jest renders the page with QueryClient and a mocked API.
- Playwright opens `/collections` on the running app.
