# Installation

## Requirements

- Python 3.12
- Poetry 2.5.3
- Node.js 18+
- Docker Compose V2
- 8 GB RAM minimum, 16 GB recommended

## Install

```bash
git clone https://github.com/manavgup/rag_modulo.git
cd rag_modulo
cp .env.example .env
make local-dev-setup
```

`make local-dev-setup` creates the Poetry virtualenv and runs `npm install` in `frontend/`.

## Start

```bash
make local-dev-infra
make local-dev-all
```

See [Quick start](getting-started.md).
