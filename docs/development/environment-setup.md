# Environment setup

## Requirements

- Python 3.12
- Poetry 2.5.3
- Node.js 18+
- Docker Compose V2

## Setup

```bash
git clone https://github.com/manavgup/rag_modulo.git
cd rag_modulo
cp .env.example .env
make local-dev-setup
make local-dev-infra
```

Edit `.env` before starting the backend. See [Configuration](../configuration.md).

Codespaces notes: [codespaces.md](codespaces.md).
