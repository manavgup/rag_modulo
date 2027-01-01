"""Compose, Helm, and env examples must not configure WatsonX."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
FILES = [
    ROOT / "docker-compose.yml",
    ROOT / "docker-compose-e2e.yml",
    ROOT / "env.example",
    ROOT / ".env.example",
    ROOT / "deployment" / "helm" / "rag-modulo" / "templates" / "backend-deployment.yaml",
    ROOT / "deployment" / "helm" / "rag-modulo" / "templates" / "configmap.yaml",
    ROOT / "deployment" / "helm" / "rag-modulo" / "values.yaml",
]


def test_runtime_config_has_no_watsonx_env() -> None:
    hits: list[str] = []
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        if "WATSONX" in text or "watsonx" in text.lower():
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []
