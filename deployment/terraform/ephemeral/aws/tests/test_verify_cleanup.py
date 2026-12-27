"""Mock AWS responses; no AWS credentials or AWS CLI needed."""
import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "verify_cleanup.py"
spec = importlib.util.spec_from_file_location("verify_cleanup", path)
assert spec is not None and spec.loader is not None
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


class VerifyCleanupTests(unittest.TestCase):
    def fake(self, args, not_found=None):
        service, operation = args[:2]
        if service == "sts":
            return {"Account": "123456789012"}
        if service in {"scheduler", "iam"}:
            self.assertIsNotNone(not_found)
            self.assertIn("rag-test-test-run", args[-1])
            return None
        if service == "resourcegroupstaggingapi":
            self.assertIn("Key=RunId,Values=test-run", args)
            return {"ResourceTagMappingList": []}
        self.assertIn("Name=tag:RunId,Values=test-run", args)
        self.assertIn("Name=tag:Purpose,Values=ephemeral-test", args)
        inventory = {
            "describe-instances": "Reservations",
            "describe-volumes": "Volumes",
            "describe-vpcs": "Vpcs",
            "describe-subnets": "Subnets",
            "describe-internet-gateways": "InternetGateways",
            "describe-route-tables": "RouteTables",
            "describe-security-groups": "SecurityGroups",
            "describe-key-pairs": "KeyPairs",
        }
        return {inventory[operation]: []}

    def test_only_tagged_inventory_and_exact_names(self):
        with patch.object(verify, "_aws", side_effect=self.fake):
            self.assertEqual(verify.verify_cleanup("test-run", "123456789012"), [])

    def test_wrong_account_aborts(self):
        with patch.object(verify, "_aws", return_value={"Account": "111111111111"}) as aws:
            with self.assertRaisesRegex(RuntimeError, "Wrong AWS account"):
                verify.verify_cleanup("test-run", "123456789012")
            self.assertEqual(aws.call_count, 1)

    def test_stopped_vm_still_blocks_a_clean_result(self):
        def fake_with_instance(args, not_found=None):
            if args[:2] == ["ec2", "describe-instances"]:
                return {"Reservations": [{"Instances": [{"InstanceId": "i-test", "State": {"Name": "stopped"}}]}]}
            return self.fake(args, not_found)
        with patch.object(verify, "_aws", side_effect=fake_with_instance):
            self.assertEqual(verify.verify_cleanup("test-run", "123456789012"), ["instance i-test"])

    def test_permission_failure_never_counts_as_clean(self):
        def fail(args, not_found=None):
            if args[:2] == ["ec2", "describe-volumes"]:
                raise RuntimeError("permission denied")
            return self.fake(args, not_found)
        with patch.object(verify, "_aws", side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, "permission denied"):
                verify.verify_cleanup("test-run", "123456789012")

    def test_invalid_run_id_never_calls_cloud(self):
        with patch.object(verify, "_aws") as aws:
            with self.assertRaises(ValueError):
                verify.verify_cleanup("*", "123456789012")
            aws.assert_not_called()


if __name__ == "__main__":
    unittest.main()
