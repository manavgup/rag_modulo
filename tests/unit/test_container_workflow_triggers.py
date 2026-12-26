"""Guard container CI event boundaries and image build inputs (issue #346)."""

from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _triggers(workflow: str) -> dict[str, Any]:
    # BaseLoader preserves the YAML 1.2 "on" key as a string.
    return yaml.load((WORKFLOWS / workflow).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["on"]


def _matches_paths(changed_paths: list[str], filters: list[str]) -> bool:
    """Evaluate the literal and ** patterns used here, including ordered exclusions.

    This covers the patterns used by these two workflows, not the entire Actions
    glob grammar. GitHub triggers a workflow if any changed path is included.
    """
    for path in changed_paths:
        included = False
        for pattern in filters:
            if fnmatchcase(path, pattern.removeprefix("!")):
                included = not pattern.startswith("!")
        if included:
            return True
    return False


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "docs/development/setup.md", "backend/README.md", "frontend/README.md"], False),
        (["pyproject.toml"], True),
        (["poetry.lock"], True),
        ([".dockerignore"], True),
        (["backend/rag_solution/services/pipeline_service.py"], True),
        (["backend/Dockerfile.backend"], True),
        (["backend/Dockerfile.backend.dockerignore"], True),
        (["frontend/src/App.tsx"], True),
        (["frontend/package-lock.json"], True),
        (["frontend/default.conf"], True),
        (["frontend/Dockerfile.frontend"], True),
        ([".github/workflows/publish.yml"], True),
        (["docker-compose-infra.yml"], False),
        (["docs/development/setup.md", "poetry.lock"], True),
    ],
)
def test_main_publish_path_filter(paths: list[str], expected: bool) -> None:
    triggers = _triggers("publish.yml")
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"]["branches"] == ["main"]
    assert _matches_paths(paths, triggers["push"]["paths"]) == expected


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "docs/development/setup.md", "backend/README.md", "frontend/README.md"], False),
        (["pyproject.toml"], True),
        (["poetry.lock"], True),
        ([".dockerignore"], True),
        (["backend/Dockerfile.backend"], True),
        (["backend/Dockerfile.backend.dockerignore"], True),
        (["backend/rag_solution/services/pipeline_service.py"], False),
        (["frontend/src/App.tsx"], False),
        ([".devcontainer/devcontainer.json"], True),
        (["docker-compose.dev.yml"], True),
        (["docker-compose.hotreload.yml"], True),
        (["docker-compose-infra.yml"], True),
        ([".github/workflows/dev-environment-ci.yml"], True),
        (["docs/development/setup.md", "poetry.lock"], True),
    ],
)
def test_pr_dev_build_path_filter(paths: list[str], expected: bool) -> None:
    triggers = _triggers("dev-environment-ci.yml")
    assert set(triggers) == {"pull_request", "workflow_dispatch"}
    assert triggers["pull_request"]["branches"] == ["main", "develop"]
    assert _matches_paths(paths, triggers["pull_request"]["paths"]) == expected
