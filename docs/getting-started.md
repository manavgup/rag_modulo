# Quick start

This is the same flow as the root `README.md`. Commands come from the current `Makefile`.

## Prerequisites

- Python 3.12
- Poetry 2.5.3
- Node.js 18+
- Docker Compose V2

## Steps

```bash
git clone https://github.com/manavgup/rag_modulo.git
cd rag_modulo
cp .env.example .env
```

Edit `.env`:

- `JWT_SECRET_KEY`
- `OPENAI_API_KEY` and/or `ANTHROPIC_API_KEY`
- For local development without OIDC: `SKIP_AUTH=true` and `DEVELOPMENT_MODE=true`

Then:

```bash
make local-dev-setup
make local-dev-infra
make local-dev-all
make local-dev-status
```

Open http://localhost:3000.

## First collection

1. Create a collection
2. Upload a PDF or other supported document
3. Wait until status is ready
4. Ask a question

The UI sends:

```http
POST /api/collections
POST /api/conversations
POST /api/conversations/{id}/messages
```

## Stop

```bash
make local-dev-stop
```

## Next

- [Search pipeline](features/search-pipeline.md)
- [Configuration](configuration.md)
- [API endpoints](api/endpoints.md)
