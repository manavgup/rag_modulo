"""Guard the Codespaces browser port allowlist; no service or tunnel is opened."""

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def test_only_backend_and_frontend_ports_are_forwarded():
    config = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
    assert sorted(config["forwardPorts"]) == [3000, 8000]
    attributes = config["portsAttributes"]
    for port in ("3000", "8000"):
        assert attributes[port]["onAutoForward"] == "notify"


def test_non_ui_ports_are_not_auto_forwarded():
    config = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
    attributes = config["portsAttributes"]
    # Includes known infrastructure, optional profiles, isolated test ports and
    # an arbitrary new service: unspecified ports must also be ignored.
    assert config["otherPortsAttributes"]["onAutoForward"] == "ignore"
    for port in ("5001", "5432", "19530", "9000", "9001", "6379", "3001", "8001", "5434", "12345"):
        assert attributes.get(port, config["otherPortsAttributes"])["onAutoForward"] == "ignore"
    for port, options in attributes.items():
        if port not in {"3000", "8000"}:
            assert options["onAutoForward"] == "ignore"
