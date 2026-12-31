# SQLAlchemy 2.1 test collection without greenlet

**Status:** Fix spec for the main Atomic Tests collection break after #1036.  
**Baseline:** `main` at `08f3ff28`. SQLAlchemy stays 2.1.10.

## Goal

`pytest tests/ -m atomic` must collect every module under `tests/`. The running app keeps the sync SQLAlchemy stack. Do not add `greenlet` or `sqlalchemy[asyncio]` unless application code imports async SQLAlchemy.

## What broke

SQLAlchemy 2.1 no longer installs `greenlet` by default. `poetry.lock` dropped it. `tests/integration/test_podcast_generation_integration.py` still does `from sqlalchemy.ext.asyncio import AsyncSession`. Importing that module raises `ModuleNotFoundError: No module named 'greenlet'`. Pytest collection stops, so the atomic selection never runs and `lint-and-unit` is skipped.

Required PR checks missed this because `04-pytest.yml` runs only `tests/unit/`, and `05-ci.yml` runs on a PR only when the gate files themselves change.

## Runtime vs test

```mermaid
flowchart TD
  UI["React UI / FastAPI"] --> R["Routers Depends get_db"]
  R --> DB["database.py create_engine + SessionLocal"]
  DB --> S["sqlalchemy.orm.Session"]
  S --> PS["PodcastService session: Session"]
  S --> VS["VoiceService session: Session"]
  IMG["Docker poetry sync --only main"] --> DB
  CI["05-ci.yml pytest tests/ -m atomic"] --> COL["Collect every tests/ module"]
  COL --> BAD["test_podcast_generation_integration.py imports AsyncSession"]
  BAD --> GL["sqlalchemy.ext.asyncio needs greenlet"]
  GL --> FAIL["Collection error: 198 atomic tests never run"]
```

The app path never imports `sqlalchemy.ext.asyncio`. The Docker image installs the main lock group only. Podcast generation uses `PodcastService(session: Session, ...)`.

## Steps

1. Confirm application packages import `sqlalchemy.orm.Session` and `create_engine`, not `AsyncSession` / `create_async_engine`.
2. Confirm `poetry.lock` has SQLAlchemy 2.1.10 and no `greenlet` package.
3. Add a unit test that imports the real podcast service and the collected integration module, and that fails while that module still imports `AsyncSession` without greenlet.
4. Change the podcast integration mocks from `Mock(spec=AsyncSession)` to `Mock(spec=Session)`, matching `PodcastService` and `tests/unit/services/test_podcast_service_unit.py`.
5. Keep SQLAlchemy 2.1. Leave `pyproject.toml` / `poetry.lock` unchanged.
6. Re-run the `05-ci.yml` isolation selection and static checks from a fresh Poetry 2.5.3 lock install.

## Calls

```python
# backend/rag_solution/file_management/database.py
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker
engine = create_engine(_default_database_url, echo=False)
SessionLocal = sessionmaker(..., bind=engine)

# backend/rag_solution/services/podcast_service.py
from sqlalchemy.orm import Session
def __init__(self, session: Session, collection_service, search_service): ...

# tests/integration/test_podcast_generation_integration.py  (broken)
from sqlalchemy.ext.asyncio import AsyncSession
session = Mock(spec=AsyncSession)

# same file after the fix
from sqlalchemy.orm import Session
session = Mock(spec=Session)
```

## Acceptance

- Importing `rag_solution.file_management.database` and `PodcastService` works in a lock install with no greenlet.
- Collecting `tests/integration/test_podcast_generation_integration.py` succeeds in that same install.
- `poetry run pytest tests/ -m atomic` completes collection and runs the selected tests.
- Application dependency list stays sync SQLAlchemy 2.1.10 + psycopg2.
