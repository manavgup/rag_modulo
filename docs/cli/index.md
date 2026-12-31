# CLI

Run from the repository root:

```bash
./rag-cli --help
```

This wraps `poetry run python -m rag_solution.cli.main` in `backend/`.

## Groups

- `auth`
- `users`
- `collections`
- `documents`
- `search`
- `health`
- `config`
- `providers`
- `pipelines`

Example:

```bash
./rag-cli search query <collection-id> "What is this document about?"
```

The backend must be running at `http://localhost:8000` unless `--api-url` is set.

Note: some conversation CLI commands still call the deprecated `/api/chat` routes. Prefer the REST conversation API documented in [Endpoints](../api/endpoints.md).
