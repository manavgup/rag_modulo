"""Dead-code removal: legacy /api/chat router is gone."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
ROUTER = ROOT / "backend" / "rag_solution" / "router" / "chat_router.py"
MAIN = ROOT / "backend" / "main.py"
LEGACY_API_TEST = ROOT / "backend" / "tests" / "api" / "test_chat_router_tdd.py"


def test_chat_router_module_removed() -> None:
    assert not ROUTER.exists()
    assert not LEGACY_API_TEST.exists()


def test_main_does_not_register_chat_router() -> None:
    text = MAIN.read_text(encoding="utf-8")
    assert "chat_router" not in text
    assert "conversation_router" in text


def test_production_code_does_not_import_chat_router() -> None:
    hits: list[str] = []
    roots = (
        ROOT / "backend" / "rag_solution",
        ROOT / "backend" / "core",
        ROOT / "backend" / "main.py",
    )
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
            continue
        files.extend(path for path in root.rglob("*.py") if "dev_tests" not in path.parts)
    for path in files:
        if "chat_router" in path.read_text(encoding="utf-8"):
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
