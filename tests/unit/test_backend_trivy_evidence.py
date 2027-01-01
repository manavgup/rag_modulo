"""Reject false-green backend dependency scan results."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts/check_backend_trivy.py"
WORKFLOW = ROOT / ".github/workflows/02-security.yml"


class TestBackendTrivyEvidence(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "pyproject.toml").write_text('[project]\nname = "fixture"\nversion = "0.0.0"\n')
        self.lock = self.root / "poetry.lock"
        self.lock.write_text(
            '[[package]]\nname = "Requests"\nversion = "2.19.0"\n'
            'groups = ["main"]\n[[package]]\nname = "pytest"\nversion = "8.4.2"\n'
            'groups = ["test"]\n[metadata]\nlock-version = "2.1"\n'
        )
        self.report = self.root / "report.json"
        self.data = {
            "SchemaVersion": 2,
            "ArtifactType": "filesystem",
            "Results": [
                {
                    "Target": "poetry.lock",
                    "Class": "lang-pkgs",
                    "Type": "poetry",
                    "Packages": [{"Name": "requests", "Version": "2.19.0"}, {"Name": "pytest", "Version": "8.4.2"}],
                }
            ],
        }

    def run_checker(self, *args):
        return subprocess.run(
            [sys.executable, str(CHECKER), *map(str, args)], capture_output=True, text=True, check=False
        )

    def check(self, mode="gate"):
        self.report.write_text(json.dumps(self.data))
        return self.run_checker(mode, self.lock, self.report)

    def assert_invalid(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Invalid dependency scan evidence", result.stderr)

    def test_prepare_copies_only_canonical_inputs(self):
        (self.root / "unrelated.txt").touch()
        target = self.root / "input"
        result = self.run_checker("prepare", self.root, target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(p.name for p in target.iterdir()), ["poetry.lock", "pyproject.toml"])
        self.assertEqual((target / "poetry.lock").read_bytes(), self.lock.read_bytes())

    def test_missing_or_empty_lock_rejected(self):
        self.lock.unlink()
        result = self.run_checker("prepare", self.root, self.root / "input")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Invalid dependency scan evidence", result.stderr)
        self.lock.write_text("")
        self.assert_invalid(self.run_checker("prepare", self.root, self.root / "input"))

    def test_clean_report_passes_only_with_all_locked_packages(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2/2", result.stdout)

    def test_missing_result_is_invalid_evidence(self):
        self.data.pop("Results")
        result = self.check()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Invalid dependency scan evidence", result.stderr)

    def test_wrong_target_is_invalid_evidence(self):
        self.data["Results"][0]["Target"] = "frontend/package-lock.json"
        result = self.check()
        self.assert_invalid(result)

    def test_wrong_type_is_invalid_evidence(self):
        self.data["Results"][0]["Type"] = "pip"
        self.assert_invalid(self.check())

    def test_empty_or_partial_packages_are_invalid_evidence(self):
        for packages in ([], [{"Name": "requests", "Version": "2.19.0"}]):
            with self.subTest(packages=packages):
                self.data["Results"][0]["Packages"] = packages
                self.assert_invalid(self.check())

    def test_unexpected_version_is_invalid_evidence(self):
        self.data["Results"][0]["Packages"][0]["Version"] = "2.32.4"
        self.assert_invalid(self.check())

    def test_findings_distinct_from_invalid_evidence(self):
        self.data["Results"][0]["Vulnerabilities"] = [
            {
                "VulnerabilityID": "CVE-2018-18074",
                "PkgName": "requests",
                "InstalledVersion": "2.19.0",
                "Severity": "HIGH",
                "FixedVersion": "2.20.0",
            }
        ]
        validated = self.check("validate")
        result = self.check()
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("HIGH=1", result.stdout)
        self.assertIn("Vulnerability gate blocked", result.stderr)

    def test_malformed_finding_is_invalid_evidence(self):
        self.data["Results"][0]["Vulnerabilities"] = [{"Severity": "HIGH"}]
        self.assert_invalid(self.check())

    def test_missing_and_malformed_reports_are_invalid_evidence(self):
        self.assert_invalid(self.run_checker("gate", self.lock, self.report))
        self.report.write_text("{")
        self.assert_invalid(self.run_checker("gate", self.lock, self.report))

    def test_workflow_exercises_full_lock_and_final_gate(self):
        steps = yaml.safe_load(WORKFLOW.read_text())["jobs"]["trivy-backend"]["steps"]
        scan = next(step for step in steps if "trivy-action@" in step.get("uses", ""))
        self.assertEqual(scan["with"]["format"], "json")
        self.assertIn("backend-trivy-input", scan["with"]["scan-ref"])
        self.assertEqual(scan["with"]["list-all-pkgs"], "true")
        self.assertEqual(scan["env"]["TRIVY_INCLUDE_DEV_DEPS"], "true")
        self.assertEqual(scan["with"]["severity"], "CRITICAL,HIGH")
        self.assertIn("check_backend_trivy.py gate", steps[-1]["run"])
        self.assertNotIn("continue-on-error", steps[-1])
        self.assertNotIn("continue-on-error", scan)
        self.assertEqual(scan["with"]["exit-code"], "0")
        self.assertTrue(any("CVE-2018-18074" in step.get("run", "") for step in steps))
