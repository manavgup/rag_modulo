"""SQLAlchemy 2.1 lock install must collect tests that match the sync app Session."""

import ast
import importlib
import inspect
import tomllib
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session

from rag_solution.file_management.database import SessionLocal, create_database_url, engine
from rag_solution.services.collection_service import CollectionService
from rag_solution.services.podcast_service import PodcastService
from rag_solution.services.search_service import SearchService
from rag_solution.services.voice_service import VoiceService

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
APP_ROOTS = (
    ROOT / "backend" / "rag_solution",
    ROOT / "backend" / "core",
    ROOT / "backend" / "auth",
    ROOT / "backend" / "vectordbs",
    ROOT / "backend" / "mcp_server",
    ROOT / "backend" / "main.py",
)
ASYNC_SQLALCHEMY_MARKERS = (
    "sqlalchemy.ext.asyncio",
    "create_async_engine",
    "async_sessionmaker",
    "AsyncSession",
)
PODCAST_INTEGRATION = ROOT / "tests" / "integration" / "test_podcast_generation_integration.py"


def _python_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(path for path in root.rglob("*.py") if path.is_file())


def _imported_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            names.add(f"{node.value.id}.{node.attr}")
    return names


def test_application_runtime_uses_sync_sqlalchemy_session() -> None:
    """Backend, workers-facing services, and podcast generation use sync Session."""
    offenders: list[str] = []
    for root in APP_ROOTS:
        for path in _python_files(root):
            imported = _imported_names(path)
            hits = sorted(marker for marker in ASYNC_SQLALCHEMY_MARKERS if marker in imported)
            if hits:
                offenders.append(f"{path.relative_to(ROOT)}: {hits}")
    assert offenders == []

    signature = inspect.signature(PodcastService.__init__)
    assert signature.parameters["session"].annotation is Session
    voice_signature = inspect.signature(VoiceService.__init__)
    assert voice_signature.parameters["session"].annotation is Session

    url = create_database_url()
    assert url.drivername == "postgresql+psycopg2"
    assert engine.dialect.name == "postgresql"
    assert SessionLocal.kw["bind"] is engine


def test_podcast_service_constructs_with_sync_session() -> None:
    """Real PodcastService path used by generation accepts sqlalchemy.orm.Session."""
    session = Mock(spec=Session)
    service = PodcastService(
        session=session,
        collection_service=Mock(spec=CollectionService),
        search_service=Mock(spec=SearchService),
    )
    assert service.session is session
    assert service.repository is not None


def test_lockfile_keeps_sqlalchemy_21_without_unused_greenlet() -> None:
    lock = tomllib.loads((ROOT / "poetry.lock").read_text(encoding="utf-8"))
    packages = {package["name"]: package for package in lock["package"]}
    assert packages["sqlalchemy"]["version"] == "2.1.10"
    assert "greenlet" not in packages
    extras = packages["sqlalchemy"].get("extras", {})
    assert extras.get("asyncio") == ["greenlet (>=1)"]


def test_collected_tests_import_without_sqlalchemy_asyncio_extra() -> None:
    """05-ci.yml collects every tests/ module, including unmarked integration files."""
    offenders: list[str] = []
    for path in _python_files(ROOT / "tests"):
        imported = _imported_names(path)
        if "sqlalchemy.ext.asyncio" in imported or "sqlalchemy.ext.asyncio.AsyncSession" in imported:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], (
        "Collected tests import sqlalchemy.ext.asyncio, which needs greenlet on SQLAlchemy 2.1. "
        f"The app uses sync Session. Offenders: {offenders}"
    )


def test_podcast_generation_integration_module_imports() -> None:
    """Reproduce the Atomic Tests collection import of the podcast integration module."""
    module = importlib.import_module("tests.integration.test_podcast_generation_integration")
    source = PODCAST_INTEGRATION.read_text(encoding="utf-8")
    assert module.Session is Session
    assert "from sqlalchemy.orm import Session" in source
    assert "AsyncSession" not in source
    service = PodcastService(
        session=Mock(spec=module.Session),
        collection_service=Mock(spec=CollectionService),
        search_service=Mock(spec=SearchService),
    )
    assert isinstance(service, PodcastService)
