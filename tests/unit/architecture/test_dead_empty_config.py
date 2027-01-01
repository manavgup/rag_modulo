"""Dead-code removal: empty rag_solution.config package has no callers."""

import importlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "backend" / "rag_solution" / "config"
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


def test_empty_rag_solution_config_package_removed() -> None:
    assert not PACKAGE.exists()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("rag_solution.config")


def test_production_code_does_not_import_rag_solution_config() -> None:
    hits: list[str] = []
    for path in _production_python_files():
        text = path.read_text(encoding="utf-8")
        if "rag_solution.config" in text or "rag_solution import config" in text:
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
