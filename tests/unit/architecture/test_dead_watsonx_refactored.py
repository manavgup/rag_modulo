"""Dead-code removal: watsonx_refactored.py has no production callers."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
MODULE = ROOT / "backend" / "vectordbs" / "utils" / "watsonx_refactored.py"
PRODUCTION_ROOTS = (
    ROOT / "backend" / "rag_solution",
    ROOT / "backend" / "core",
    ROOT / "backend" / "vectordbs",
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


def test_watsonx_refactored_module_removed() -> None:
    assert not MODULE.exists()


def test_production_code_does_not_import_watsonx_refactored() -> None:
    hits: list[str] = []
    for path in _production_python_files():
        if path == MODULE:
            continue
        text = path.read_text(encoding="utf-8")
        if "watsonx_refactored" in text:
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
