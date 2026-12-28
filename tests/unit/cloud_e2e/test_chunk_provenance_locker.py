"""Unit tests for cloud E2E chunk provenance checks and locker rendering."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
PROVENANCE_JS = ROOT / "cloud-e2e" / "scripts" / "search-provenance.js"
LOCKER_JS = ROOT / "cloud-e2e" / "scripts" / "generate-evidence-locker.js"
FIXTURE_SEARCH = Path(__file__).resolve().parent / "fixtures" / "provenance-search-ibm-2024.json"
ARTIFACT_DIR = Path("/opt/cursor/artifacts")


def _node_eval(script: str) -> str:
    return subprocess.run(
        ["node", "-e", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_validate_primary_search_passes_with_prompt_figure() -> None:
    payload = json.loads(FIXTURE_SEARCH.read_text(encoding="utf-8"))
    out = _node_eval(
        f"""
        const p = require({json.dumps(str(PROVENANCE_JS))});
        const search = {json.dumps(payload)};
        const problems = p.validatePrimarySearch(search);
        console.log(JSON.stringify(problems));
        """
    )
    assert json.loads(out.strip()) == []


def test_validate_primary_search_fails_without_provenance() -> None:
    out = _node_eval(
        f"""
        const p = require({json.dumps(str(PROVENANCE_JS))});
        const problems = p.validatePrimarySearch({{ expected_amount: '62,753', citations: [] }});
        console.log(JSON.stringify(problems));
        """
    )
    problems = json.loads(out.strip())
    assert any("chunk_provenance" in msg for msg in problems)


def test_negative_control_rejects_figure_in_answer() -> None:
    out = _node_eval(
        f"""
        const p = require({json.dumps(str(PROVENANCE_JS))});
        const problems = p.evaluateNegativeControl({{
          expected_amount: '62,753',
          answer: 'Revenue was 62,753 million',
          chunk_provenance: {{ prompt: [] }},
        }});
        console.log(JSON.stringify(problems));
        """
    )
    assert json.loads(out.strip())


def test_locker_html_includes_prompt_chunks_section(tmp_path: Path) -> None:
    aws_dir = tmp_path / "evidence" / "aws"
    searches_dir = aws_dir / "searches"
    searches_dir.mkdir(parents=True)
    (searches_dir / "ibm-2024.json").write_text(FIXTURE_SEARCH.read_text(encoding="utf-8"), encoding="utf-8")
    acceptance = {
        "overall_status": "PASSED",
        "searches": [json.loads(FIXTURE_SEARCH.read_text(encoding="utf-8"))],
        "provenance_controls": {
            "negative": {"passed": True, "problems": []},
            "ablation": {"passed": True, "problems": []},
        },
        "collections": [],
        "screenshots": [],
        "steps": [],
    }
    (aws_dir / "acceptance-results.json").write_text(json.dumps(acceptance, indent=2), encoding="utf-8")
    out_html = tmp_path / "evidence-locker.html"
    evidence_root = tmp_path / "evidence"
    script = f"""
const {{ generateEvidenceLocker }} = require({json.dumps(str(LOCKER_JS))});
generateEvidenceLocker({{
  evidenceRoot: {json.dumps(str(evidence_root))},
  outputPath: {json.dumps(str(out_html))},
  awsStatus: 'success',
  azureStatus: 'skipped',
  runId: 'provenance-sample',
  githubSha: 'deadbeef',
  githubRef: 'refs/heads/main',
  manifest: [],
}});
"""
    subprocess.run(["node", "-e", script], cwd=ROOT, check=True, capture_output=True, text=True)
    html = out_html.read_text(encoding="utf-8")
    assert "Chunks sent to the model" in html
    assert "Grounding controls" in html
    assert "top-chunk" in html

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    sample_html = ARTIFACT_DIR / "provenance-locker-sample.html"
    sample_html.write_text(html, encoding="utf-8")

    screenshot_script = tmp_path / "screenshot.cjs"
    screenshot_script.write_text(
        f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const browser = await chromium.launch();
  const page = await browser.newPage({{ viewport: {{ width: 1200, height: 900 }} }});
  await page.goto('file://{out_html}');
  await page.locator('.search-card').first().screenshot({{ path: '{ARTIFACT_DIR / "provenance-locker-sample.png"}' }});
  await browser.close();
}})();
""",
        encoding="utf-8",
    )
    env = {**os.environ}
    pw_root = Path("/tmp/cloud-e2e-playwright/node_modules")
    if pw_root.is_dir():
        env["NODE_PATH"] = str(pw_root)
    try:
        subprocess.run(
            ["node", str(screenshot_script)],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        pytest.skip("Playwright not available for locker sample screenshot")