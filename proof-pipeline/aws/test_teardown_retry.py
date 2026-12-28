"""Repeating scoped destroy/retirement is read-only when already empty."""
import json,pathlib,tempfile,unittest
from unittest.mock import patch
import pipeline as p
import retire_control as r
from verify_destroy import validate
from test_candidate import END,fixture,clients,ENV,NOW,TAGS
from cleanup_handler import execute,RUN
import datetime as dt

ACCOUNT="123456789012"

class Fake:
    def __init__(self):
        self.calls=[];self.target=False;self.residual=False
    def __call__(self,*args,**kw):
        self.calls.append(args);cmd=args[:2]
        if cmd==("sts","get-caller-identity"):return {"Account":ACCOUNT,"Arn":"arn:aws:iam::"+ACCOUNT+":user/owner"}
        listed={("iam","list-roles"):"Roles",("iam","list-instance-profiles"):"InstanceProfiles",
                ("iam","list-policies"):"Policies",("s3api","list-buckets"):"Buckets",
                ("lambda","list-functions"):"Functions",("scheduler","list-schedule-groups"):"ScheduleGroups",
                ("logs","describe-log-groups"):"logGroups"}
        if cmd in listed:
            return {listed[cmd]:[{"RoleName":p.ROLE}] if cmd==("iam","list-roles") and self.residual else []}
        if args[0]=="ec2" and args[1].startswith("describe-"):
            key={"describe-instances":"Reservations","describe-volumes":"Volumes","describe-vpcs":"Vpcs",
                 "describe-subnets":"Subnets","describe-internet-gateways":"InternetGateways",
                 "describe-route-tables":"RouteTables","describe-security-groups":"SecurityGroups",
                 "describe-key-pairs":"KeyPairs"}[args[1]]
            return {key:[{"VolumeId":"vol-fixture"}] if self.target and key=="Volumes" else []}
        raise AssertionError(args)

class TestRetry(unittest.TestCase):
    def test_completed_owner_retirement_recheck_no_writes(self):
        fake=Fake()
        with patch.object(r,"aws",fake):
            self.assertTrue(r.already_retired({"account":ACCOUNT}))
            self.assertTrue(r.already_retired({"account":ACCOUNT}))
        self.assertTrue(all(a[1].startswith(("get-","list-","describe-")) for a in fake.calls))
    def test_remaining_target_blocks_already_retired(self):
        fake=Fake();fake.target=True
        with patch.object(r,"aws",fake),self.assertRaises(ValueError):
            r.already_retired({"account":ACCOUNT})
    def test_remaining_control_not_treated_as_done(self):
        fake=Fake();fake.residual=True
        with patch.object(r,"aws",fake):
            self.assertFalse(r.already_retired({"account":ACCOUNT}))
    def test_independent_cleanup_empty_twice_no_writes(self):
        c=clients()
        for _ in range(2):
            self.assertTrue(execute({"run_id":RUN,"mode":"cleanup"},c,ENV,NOW+dt.timedelta(hours=2),lambda _:None)["empty"])
        for meth in ("terminate_instances","delete_volume","delete_vpc","delete_key_pair"):
            getattr(c["ec2"],meth).assert_not_called()
    def test_destroy_empty_plan_no_apply(self):
        self.assertFalse(validate({"errored":False,"applyable":False,"resource_changes":[]},END))
        with tempfile.TemporaryDirectory() as d,patch.object(p,"tf") as tf,patch.object(p,"call",return_value="ALREADY_EMPTY\n"),patch.object(p,"controller_empty") as verify:
            tf.return_value="{}";c={"expires_at":END};p.cleanup(c,pathlib.Path(d),pathlib.Path(d)/"vars")
            self.assertFalse(any(args[1]=="apply" for args,kw in tf.call_args_list))
            verify.assert_called_once()
    def test_destroy_refuses_drift_or_retained_resource(self):
        row={"mode":"managed","address":"aws_vpc.test","type":"aws_vpc",
             "change":{"actions":["delete"],"before":{"tags_all":TAGS},"after":None}}
        self.assertTrue(validate({"errored":False,"applyable":True,"resource_changes":[row]},END))
        for bad in (row|{"address":"aws_vpc.foreign"},
                    row|{"change":{"actions":["no-op"],"before":{"tags_all":TAGS},"after":{"tags_all":TAGS}}}):
            with self.assertRaises(ValueError):validate({"errored":False,"applyable":True,"resource_changes":[bad]},END)
    def test_repeat_apply_refuses_changed_baseline_before_payload_or_tf(self):
        c={"source_commit":"a"*40};saved=b"exact plan";h=p.sha(saved)
        meta={"scope_sha256":p.sha(p.canonical(c)),"source_commit":"a"*40,"payload_sha256":"b"*64,"plan_sha256":h,"run_id":"123","baseline_state_sha256":None}
        with tempfile.TemporaryDirectory() as d,patch.object(p,"preflight"),patch.object(p,"baseline_state",return_value="c"*64),patch.object(p,"init") as tf,patch.dict(p.os.environ,{"GITHUB_RUN_ID":"123","AWS_APPROVED_PLAN_SHA256":h}):
            def get(c,name,path,*a,**kw):
                if name=="plan-metadata.json":path.write_text(json.dumps(meta))
                elif name=="plan.tfplan":path.write_bytes(saved)
                else:raise AssertionError("Unexpected payload/state write after replay")
            with patch.object(p,"get",side_effect=get),self.assertRaisesRegex(ValueError,"repeated apply refused"):p.apply(c,pathlib.Path(d))
            tf.assert_not_called()

    def test_repeat_apply_refuses_noncreate_plan(self):
        from verify_plan import verify
        plan,values=fixture();plan["resource_changes"][0]["change"]["actions"]=["no-op"]
        with self.assertRaises(ValueError):verify(plan,values,NOW)
if __name__=="__main__":unittest.main()
