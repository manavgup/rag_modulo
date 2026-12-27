"""Mock CLI inventory; no Azure account or credentials required."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "verify_cleanup.py"
spec = importlib.util.spec_from_file_location("verify_cleanup", path)
assert spec is not None and spec.loader is not None
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)
SUBSCRIPTION = "00000000-0000-4000-8000-000000000000"


class VerifyCleanupTests(unittest.TestCase):
    def test_exact_group_and_subscription(self) -> None:
        with patch.object(verify, "_az", side_effect=[{"id": SUBSCRIPTION}, False]) as az:
            self.assertTrue(verify.verify_cleanup("fixture-001", SUBSCRIPTION))
            az.assert_called_with(
                ["group", "exists", "--name", "rag-ephemeral-fixture-001", "--subscription", SUBSCRIPTION]
            )

    def test_group_still_present_is_not_clean(self) -> None:
        with patch.object(verify, "_az", side_effect=[{"id": SUBSCRIPTION}, True]):
            self.assertFalse(verify.verify_cleanup("fixture-001", SUBSCRIPTION))

    def test_wrong_subscription_aborts(self) -> None:
        with patch.object(verify, "_az", return_value={"id": "other"}) as az:
            with self.assertRaisesRegex(RuntimeError, "Wrong Azure subscription"):
                verify.verify_cleanup("fixture-001", SUBSCRIPTION)
            self.assertEqual(az.call_count, 1)

    def test_cli_failure_does_not_prove_absence(self) -> None:
        with patch.object(verify, "_az", side_effect=[{"id": SUBSCRIPTION}, RuntimeError("CLI failed")]):
            with self.assertRaisesRegex(RuntimeError, "CLI failed"):
                verify.verify_cleanup("fixture-001", SUBSCRIPTION)

    def test_malformed_cli_response_does_not_prove_absence(self) -> None:
        with patch.object(verify, "_az", side_effect=[{"id": SUBSCRIPTION}, "false"]):
            with self.assertRaisesRegex(RuntimeError, "invalid data"):
                verify.verify_cleanup("fixture-001", SUBSCRIPTION)

    def test_invalid_run_or_subscription_never_calls_cloud(self) -> None:
        with patch.object(verify, "_az") as az:
            with self.assertRaises(ValueError):
                verify.verify_cleanup("*", SUBSCRIPTION)
            with self.assertRaises(ValueError):
                verify.verify_cleanup("fixture-001", "invalid")
            az.assert_not_called()


if __name__ == "__main__":
    unittest.main()
