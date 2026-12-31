# API

The backend serves REST under `http://localhost:8000`.

- Search: `POST /api/search`
- Chat: `POST /api/conversations/{id}/messages`
- Collections: `/api/collections`
- Auth: `/api/auth`

See [Endpoints](endpoints.md) and Swagger at `/docs`.

The search UI uses REST. WebSocket search is not the active path.
