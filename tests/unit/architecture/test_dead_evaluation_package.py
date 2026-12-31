"""Dead-code removal: rag_solution.evaluation has no production callers."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PACKAGE = ROOT / "backend" / "rag_solution" / "evaluation"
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


def test_evaluation_package_removed() -> None:
    assert not PACKAGE.exists()


def test_production_code_does_not_import_evaluation_package() -> None:
    hits: list[str] = []
    for path in _production_python_files():
        if PACKAGE in path.parents or path == PACKAGE:
            continue
        text = path.read_text(encoding="utf-8")
        if "rag_solution.evaluation" in text or "RAGEvaluator" in text:
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
