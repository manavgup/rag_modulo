# RAG CLI spec

This is the contract for `rag-cli`, `rag-search`, and `rag-admin`.
Tests assert this contract.
If the code disagrees, that is a bug.

Older pages under `docs/cli/` are not this contract.
They still say `collections get`.
The shipped parser says `collections show`.
That doc command name is wrong.

## Flow

```mermaid
flowchart TD
  A[CLI entry] --> B[Parse flags and command]
  B --> C[Load profile and RAGConfig]
  C --> D[Load auth token from ~/.rag-cli]
  D --> E[HTTP client]
  E --> F[Backend endpoint]
  F --> G[Format table or JSON]
  G --> H[Exit code]
```

## Shared rules

Entry points:

- `rag-cli` → `rag_solution.cli.main:main_cli`
- `rag-search` → `rag_solution.cli.search_cli:main_search_cli`
- `rag-admin` → `rag_solution.cli.admin_cli`

Global flags:

- `--api-url` default `http://localhost:8000`
- `--profile` default `default`
- `--timeout` default `30`
- `--output` / `-o`: `table`, `json`, or `yaml`
- `--verbose` / `-v`

Auth token lives in `~/.rag-cli/tokens/<profile>.json`.
Authenticated calls send `Authorization: Bearer <token>`.

Success prints the result and exits `0`.
JSON mode prints the response body.

Documented exit codes:

- `0` success
- `1` general error
- `2` authentication error
- `3` network error
- `4` configuration error
- `5` permission error

Missing required arguments are an argparse error and exit `2`.

Unauthenticated commands print `Authentication required` and exit `2`.
A down backend exits `3`.
API `401` exits `2`.
API `403` exits `5`.
API `404` exits `1`.

## auth

### `auth login`

Intended: start login and store a token.

Code path: `commands/auth.py:AuthCommands.login`

Local login should use the backend CLI auth routes:

- `POST /api/auth/cli/start`
- `POST /api/auth/cli/token`

`GET /api/auth/login` starts the browser OIDC flow.
`POST /api/auth/login` is not a backend route.

Flags: `--username`, `--password`, `--provider`, `--no-interactive`

Success: token saved, exit `0`.
Failure: exit `2` or `1`, no token saved.

### `auth set-token`

Stores a token, then checks it.

Code path: `commands/auth.py:AuthCommands.set_token`

Call: `GET /api/auth/me`

Input: token argument

Success: prints the authenticated email, exit `0`.
Rejected token: exit `2`, token removed.

### `auth logout`

Deletes the stored token.

Code path: `commands/auth.py:AuthCommands.logout`

No backend call.

Success: exit `0`, token file gone.

### `auth status`

Reports whether the stored token still works.

Code path: `commands/auth.py:AuthCommands.status`

Call: `GET /api/auth/me`

Success: exit `0` and the user identity.
Not logged in: exit `2`.

### `auth profiles`

Lists, creates, switches, or deletes profiles.

Code path: `commands/auth.py:AuthCommands.list_profiles` and profile helpers

Success: exit `0`.

## collections

All collection commands require auth.

### `collections list`

Code path: `commands/collections.py:CollectionCommands.list_collections`

Call: `GET /api/collections`

Success: prints collections, exit `0`.
JSON includes the collection list.

### `collections create`

Code path: `commands/collections.py:CollectionCommands.create_collection`

Call: `POST /api/collections`

Input: name, optional `--description`, `--private`

Success: prints the new collection id and name, exit `0`.

### `collections show`

Code path: `commands/collections.py:CollectionCommands.get_collection`

Call: `GET /api/collections/{collection_id}`

Input: collection id, optional `--include-stats`

Success: prints that collection, exit `0`.
Unknown id: exit `1`.

### `collections update`

Code path: `commands/collections.py:CollectionCommands.update_collection`

Intended call: update the collection on the backend.

The current collection router has no collection update route.
Until that route exists, the command cannot succeed.

### `collections delete`

Code path: `commands/collections.py:CollectionCommands.delete_collection`

Call: `DELETE /api/collections/{collection_id}`

Success: exit `0`.

### `collections share`

Code path: `commands/collections.py:CollectionCommands.share_collection`

Intended: grant another user access.

Success: exit `0`.

## documents

### `documents upload`

Code path: `commands/documents.py:DocumentCommands.upload_document`

Steps:

1. `GET /api/auth/me` and read `uuid`
2. `POST /api/users/{uuid}/files?collection_id={collection_id}` as multipart

Input: collection id, file path

Success: prints file id and filename, exit `0`.
Missing file: exit `1`.

### `documents list`

Code path: `commands/documents.py:DocumentCommands.list_documents`

Call: `GET /api/collections/{collection_id}/files`

Success: prints filenames, exit `0`.

### `documents show`

Code path: `commands/documents.py:DocumentCommands.get_document`

Call: a backend route that returns one file.
The collection file routes are under `/api/collections/{collection_id}/files/...`.

Success: prints the document, exit `0`.

### `documents delete`

Code path: `commands/documents.py:DocumentCommands.delete_document`

Call: `DELETE /api/users/{uuid}/files/{file_id}`

Success: exit `0`.

### `documents batch-upload`

Not implemented. Exit `1`.

## search

### `search query`

Code path: `commands/search.py:SearchCommands.query`

Steps:

1. `GET /api/auth/me` and read `uuid`
2. `POST /api/search` with `question`, `collection_id`, `user_id`, and `config_metadata.max_chunks`

Success: prints the answer and sources, exit `0`.

### `search explain`

Code path: `commands/search.py:SearchCommands.explain`

Intended: explain retrieval for a query.

The search router only registers `POST /api/search`.
Until an explain route exists, the command cannot succeed.

### `search batch`

Not implemented. Exit `1`.

### `rag-search`

Code path: `search_cli.py:main_search_cli`

Same search call as `search query`.

Required: query and `--collection`.

Success: exit `0`.

## health

### `health check`

Code path: `commands/health.py:HealthCommands.check_health`

Call: `GET /api/health`

Success: status `healthy`, exit `0`.
Unhealthy backend: exit `1`.

### `health check --database`

Intended call: a database health route.

Only `/api/health` exists today.
The flag cannot succeed until that route exists.

### `health check --vector-db`

Intended call: a vector DB health route.

Only `/api/health` exists today.
The flag cannot succeed until that route exists.

## config

### `config show`

Code path: `commands/config.py:ConfigCommands.get_current_profile`

Reads `~/.rag-cli/current.txt`, or `default`.

Success: prints the profile, exit `0`.
No backend call.

### `config validate`

Intended: validate CLI settings and exit `0` when they are valid.

### `config reset`

Intended: reset CLI config and exit `0`.

## users

### `users show`

Code path: `commands/users.py:UserCommands.get_user`

Call: `GET /api/users/{user_id}`

Success: prints the user, exit `0`.

### `users list`

Intended: list users.

`GET /api/users` is not a list route.
The backend user routes are `POST /api/users/` and `GET /api/users/{user_id}`.

### `users create`

Code path: `commands/users.py:UserCommands.create_user`

Call: `POST /api/users/`

The backend requires `ibm_id`, `email`, and `name`.

## pipelines

### `pipelines list`

Code path: `commands/pipelines.py:PipelineCommands.list_pipelines`

Call: `GET /api/users/{uuid}/pipelines`

The user id must be the UUID from `GET /api/auth/me`.

Success: exit `0`.

## providers

### `providers list`

Code path: `commands/providers.py:ProviderCommands.list_providers`

Call: `GET /api/users/{uuid}/llm-providers`

The user id must be the UUID from `GET /api/auth/me`.

Success: exit `0`.

## conversations

`rag-cli` does not register a conversations command.

`commands/conversations.py` still calls `/api/chat/...`.
The current conversation API is `/api/conversations`.
Issue #1019 tracks that cleanup.

## Failure paths

- Backend down: exit `3`, error text on the terminal
- Bad or missing token: exit `2`
- Wrong owner or forbidden: exit `5`
- Bad arguments: exit `2`
- Missing config file: `config show` still prints `default` and exits `0`
