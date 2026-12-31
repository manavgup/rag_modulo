"""AST helpers for architecture acceptance tests."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SERVICES = ROOT / "backend" / "rag_solution" / "services"
BACKEND = ROOT / "backend"
DEPENDENCIES = BACKEND / "rag_solution" / "core" / "dependencies.py"


def _call_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def calls_named(path: Path, suffix: str) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    hits: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name and name.endswith(suffix):
                hits.append(f"{path.relative_to(ROOT)}:{node.lineno}:{name}")
    return hits


def service_constructors_in_services() -> list[str]:
    hits: list[str] = []
    for path in sorted(SERVICES.rglob("*.py")):
        hits.extend(calls_named(path, "Service"))
    return hits


def service_constructors_outside_composition_root() -> list[str]:
    hits: list[str] = []
    skip = {DEPENDENCIES.resolve()}
    for path in sorted(BACKEND.rglob("*.py")):
        if path.resolve() in skip:
            continue
        if "dev_tests" in path.parts or "tests" in path.parts:
            continue
        hits.extend(calls_named(path, "Service"))
    return hits


def factory_constructors() -> list[str]:
    hits: list[str] = []
    for path in sorted(BACKEND.rglob("*.py")):
        if "dev_tests" in path.parts or "tests" in path.parts:
            continue
        hits.extend(calls_named(path, "LLMProviderFactory"))
    return hits
