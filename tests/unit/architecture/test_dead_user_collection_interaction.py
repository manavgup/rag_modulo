"""Dead-code removal: UserCollectionInteractionService has no production callers."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SERVICE = ROOT / "backend" / "rag_solution" / "services" / "user_collection_interaction_service.py"
UNIT_TEST = ROOT / "tests" / "unit" / "services" / "test_user_collection_interaction_service.py"
PRODUCTION_ROOTS = (
    ROOT / "backend" / "rag_solution",
    ROOT / "backend" / "core",
    ROOT / "backend" / "main.py",
)


def _production_python_files() -> list[Path]:
    files: list[Path] = []
    for root in PRODUCTION_ROOTS:
        if root.is_file():
            files.append(root)
            continue
        files.extend(path for path in root.rglob("*.py") if "dev_tests" not in path.parts)
    return files


def test_user_collection_interaction_service_module_removed() -> None:
    assert not SERVICE.exists()
    assert not UNIT_TEST.exists()


def test_production_code_does_not_import_user_collection_interaction() -> None:
    hits: list[str] = []
    for path in _production_python_files():
        text = path.read_text(encoding="utf-8")
        if "user_collection_interaction_service" in text or "UserCollectionInteractionService" in text:
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
