"""Baseline backend reachability and real infrastructure health over HTTP."""

import json
import os
import re
from urllib.request import urlopen

import pytest

pytestmark = pytest.mark.e2e


def test_backend_health_over_actual_http() -> None:
    """Fail closed without the isolated runner; never fall back to a dev server."""
    base_url = os.environ.get("E2E_BASE_URL", "")
    assert re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", base_url), "Run make test-e2e"
    with urlopen(f"{base_url}/api/health", timeout=30) as response:
        assert response.status == 200
        body = json.load(response)
    assert body["status"] == "healthy"
    for component in ("datastore", "vectordb", "file_system"):
        assert body["components"][component]["status"] == "healthy", component
    # This is an explicit credential-free infrastructure smoke, not an LLM test.
    assert body["components"]["watsonx"]["status"] == "skipped"
