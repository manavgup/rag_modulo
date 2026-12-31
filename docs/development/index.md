# Development

## Setup

```bash
git clone https://github.com/manavgup/rag_modulo.git
cd rag_modulo
cp .env.example .env
make local-dev-setup
make local-dev-infra
make local-dev-all
```

## Daily loop

1. Change code
2. Backend reloads on port 8000
3. Frontend reloads on port 3000
4. Run `make test-unit-fast` and `make quick-check`

## Useful commands

| Command | Purpose |
|---|---|
| `make local-dev-status` | Show running services |
| `make local-dev-stop` | Stop infra, backend, frontend |
| `make test-atomic` | Fast schema tests |
| `make test-integration` | Needs infra |
| `make lint` | Ruff + MyPy |

See [workflow](workflow.md) and [CLAUDE.md](https://github.com/manavgup/rag_modulo/blob/main/CLAUDE.md).
