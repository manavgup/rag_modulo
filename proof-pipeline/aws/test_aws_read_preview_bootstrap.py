"""Fixture tests. No actual AWS CLI or account requests."""
import copy
import datetime as dt
import importlib.util
import pathlib
import unittest
from unittest import mock

p=pathlib.Path(__file__).with_name("aws_read_preview_bootstrap.py")
s=importlib.util.spec_from_file_location("aws_reader_bootstrap",p)
m=importlib.util.module_from_spec(s)
s.loader.exec_module(m)
ACC="111222333444"
EXP=(dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

class FakeAWS:
    def __init__(self):
        self.calls=[]; self.role=None; self.policy=None; self.managed=[]; self.profiles=[]
        self.identity={"Account":ACC,"Arn":f"arn:aws:iam::{ACC}:user/owner"}
        self.provider={"Url":m.ISSUER,"ClientIDList":["sts.amazonaws.com"]}

    def __call__(self,*args,missing=False):
        self.calls.append(args[:2]); key=args[:2]
        if key==("sts","get-caller-identity"): return self.identity
        if key==("iam","get-open-id-connect-provider"): return self.provider
        if key==("iam","get-role"): return {"Role":copy.deepcopy(self.role)} if self.role else None
        if key==("iam","list-attached-role-policies"): return {"AttachedPolicies":self.managed}
        if key==("iam","list-instance-profiles-for-role"): return {"InstanceProfiles":self.profiles}
        if key==("iam","list-role-policies"): return {"PolicyNames":[m.POLICY] if self.policy else []}
        if key==("iam","get-role-policy"): return {"PolicyDocument":copy.deepcopy(self.policy)}
        data,digest,tags=m.scope(ACC,EXP)
        if key==("iam","create-role"):
            assert self.role is None
            import json
            assert json.loads(args[args.index("--assume-role-policy-document")+1])==data["trust"]
            assert json.loads(args[args.index("--tags")+1])==tags
            self.role={"Arn":f"arn:aws:iam::{ACC}:role{m.PATH}{m.ROLE}",
               "Path":m.PATH,"RoleName":m.ROLE,"MaxSessionDuration":3600,
               "AssumeRolePolicyDocument":data["trust"],"Tags":tags}
            return {}
        if key==("iam","put-role-policy"):
            import json
            assert self.policy is None
            self.policy=json.loads(args[args.index("--policy-document")+1])
            assert self.policy==data["policy"]; return {}
        if key==("iam","delete-role-policy"): self.policy=None;return {}
        if key==("iam","delete-role"):
            assert self.policy is None; self.role=None; return {}
        raise AssertionError(args)

class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.f=FakeAWS(); self.patch=mock.patch.object(m,"aws",side_effect=self.f)
        self.patch.start(); self.addCleanup(self.patch.stop)
        self.data,self.digest,self.tags=m.scope(ACC,EXP)

    def run_mode(self,mode):
        return m.execute(mode,ACC,EXP,self.digest)

    def test_preview_pure_and_exact_minimal_actions(self):
        x=m.execute("preview",ACC,EXP)
        self.assertEqual(x["scope_sha256"],self.digest); self.assertEqual(self.f.calls,[])
        trust=x["scope"]["trust"]["Statement"][0]
        self.assertEqual(trust["Condition"]["StringEquals"],{m.ISSUER+":aud":"sts.amazonaws.com",m.ISSUER+":sub":m.SUBJECT})
        self.assertEqual(trust["Condition"]["DateLessThan"],{"aws:CurrentTime":EXP})
        p=x["scope"]["policy"]["Statement"]
        self.assertEqual(set(p[0]["Action"]),{"ec2:DescribeImages","ec2:DescribeInstances",
          "ec2:DescribeCapacityReservations","ec2:DescribeInstanceTypeOfferings","ec2:DescribeInstanceTypes"})
        self.assertEqual(p[0]["Condition"]["StringEquals"],{"aws:RequestedRegion":"ca-central-1"})
        self.assertEqual(p[1]["Resource"],f"arn:aws:servicequotas:ca-central-1:{ACC}:ec2/L-1216C47A")
        self.assertEqual(p[2]["Action"],"freetier:GetAccountPlanState")
        self.assertEqual(p[3]["Action"],"iam:GetOpenIDConnectProvider")
        for s in p:self.assertEqual(s["Condition"]["DateLessThan"],{"aws:CurrentTime":EXP})

    def test_create_verify_retire(self):
        self.assertEqual(self.run_mode("create")["status"],"EXACT_READER_CREATED_AND_VERIFIED")
        self.assertIn(("iam","create-role"),self.f.calls)
        self.assertIn(("iam","put-role-policy"),self.f.calls)
        self.assertEqual(self.run_mode("verify")["status"],"EXACT_READER_VERIFIED")
        self.assertEqual(self.run_mode("retire")["status"],"EXACT_READER_RETIRED_AND_ABSENT")
        self.assertIsNone(self.f.role);self.assertIsNone(self.f.policy)
        self.assertEqual(self.run_mode("retire")["status"],"EXACT_READER_ALREADY_ABSENT")

    def test_idempotent_exact_role_no_writes(self):
        self.run_mode("create"); self.f.calls.clear()
        self.assertEqual(self.run_mode("create")["status"],"EXISTING_EXACT_READER_VERIFIED_NO_WRITES")
        self.assertNotIn(("iam","create-role"),self.f.calls);self.assertNotIn(("iam","put-role-policy"),self.f.calls)

    def test_collision_blocks_no_writes(self):
        self.run_mode("create");self.f.role["Tags"]=[];self.f.calls.clear()
        with self.assertRaises(m.Stop):self.run_mode("create")
        with self.assertRaises(m.Stop):self.run_mode("retire")
        self.assertNotIn(("iam","create-role"),self.f.calls);self.assertNotIn(("iam","delete-role"),self.f.calls)

    def test_partial_creation_only_exact_retire(self):
        self.run_mode("create");self.f.policy=None;self.f.calls.clear()
        with self.assertRaises(m.Stop):self.run_mode("create")
        self.assertNotIn(("iam","put-role-policy"),self.f.calls)
        self.assertEqual(self.run_mode("retire")["status"],"EXACT_READER_RETIRED_AND_ABSENT")

    def test_root_denied_before_provider_or_mutation(self):
        self.f.identity["Arn"]=f"arn:aws:iam::{ACC}:root"
        with self.assertRaises(m.Stop):self.run_mode("create")
        self.assertEqual(self.f.calls,[("sts","get-caller-identity")])

    def test_wrong_account_and_digest_denied(self):
        with self.assertRaises(m.Stop):m.execute("create",ACC,EXP,"0"*64)
        self.assertEqual(self.f.calls,[])
        self.f.identity["Account"]="999999999999"
        with self.assertRaises(m.Stop):self.run_mode("create")
        self.assertEqual(self.f.calls,[("sts","get-caller-identity")])

    def test_bad_provider_denied(self):
        self.f.provider["ClientIDList"]=[]
        with self.assertRaises(m.Stop):self.run_mode("create")
        self.assertNotIn(("iam","create-role"),self.f.calls)

    def test_extra_managed_policy_prevents_retire(self):
        self.run_mode("create");self.f.managed=["unexpected"];self.f.calls.clear()
        with self.assertRaises(m.Stop):self.run_mode("retire")
        self.assertNotIn(("iam","delete-role"),self.f.calls)

    def test_long_expiry_rejected_locally(self):
        expiry=(dt.datetime.now(dt.timezone.utc)+dt.timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.assertRaises(m.Stop):m.execute("preview",ACC,expiry)
        self.assertEqual(self.f.calls,[])

if __name__=="__main__":
    unittest.main()
