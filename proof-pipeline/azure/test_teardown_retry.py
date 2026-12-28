"""Fixture-only repeat and isolation behavior; no Azure calls."""
import json,pathlib,tempfile,unittest
from unittest.mock import MagicMock,patch
import pipeline as p
from test_pipeline import cfg

class TestCleanupRetry(unittest.TestCase):
    def test_empty_target_destroy_noop(self):
        self.assertFalse(p.destroy_check({"errored":False,"applyable":False},cfg()))
    def test_unknown_or_retained_resource_refused(self):
        c=cfg()
        row={"mode":"managed","address":"azurerm_linux_virtual_machine.runner","type":"azurerm_linux_virtual_machine","change":{"actions":["delete"],"before":{"id":p.scope(c)+"/providers/Microsoft.Compute/virtualMachines/"+p.s.TARGET},"after":None}}
        self.assertTrue(p.destroy_check({"errored":False,"applyable":True,"resource_changes":[row]},c))
        for bad in (row|{"address":"azurerm_linux_virtual_machine.other"},row|{"change":{"actions":["no-op"],"before":{"id":"existing"},"after":{"id":"existing"}}},row|{"change":{"actions":["delete"],"before":{"id":"/unrelated"},"after":None}}):
            with self.assertRaises(ValueError):p.destroy_check({"errored":False,"applyable":True,"resource_changes":[bad]},c)
    def test_repeated_cleanup_target_absent_no_terraform_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d);m={"plan_sha256":"a"*64,"scope_sha256":"b"*64}
            p.write(path/p.REVIEW,m);p.write(path/"apply-started.json",m)
            r=MagicMock();r.azj.return_value=False
            with patch.object(p,"check_login"),patch.object(p,"approval"),patch.object(p,"tf") as tf:
                p.cleanup(r,cfg(),path);p.cleanup(r,cfg(),path)
                tf.assert_not_called()
                self.assertEqual(r.azj.call_count,2)
                r.az.assert_not_called()
    def test_apply_stale_baseline_refused_before_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            w=pathlib.Path(d);m={"baseline_state_sha256":"a"*64}
            r=MagicMock()
            def dl(r,c,kind,name,path):
                path.write_text(json.dumps(m) if name==p.REVIEW else "fixture")
            with patch.object(p,"prereq"),patch.object(p,"download",side_effect=dl),patch.object(p,"verify_meta"),patch.object(p,"approval"),patch.object(p,"baseline",return_value="b"*64),patch.object(p,"init") as init:
                with self.assertRaisesRegex(ValueError,"changed since reviewed plan"):p.apply(r,cfg(),w)
                init.assert_not_called()
                self.assertFalse((w/"apply-started.json").exists())
if __name__=="__main__":unittest.main()
