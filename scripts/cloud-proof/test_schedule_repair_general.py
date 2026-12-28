"""Offline generalized schedule repair regression; no cloud client calls.

Usage: python test_schedule_repair_general.py --bootstrap-bundle <local approved
bootstrap tar archive> --repair-source <generalized repair script>.
The original approved bundle is only read and extracted in isolated temp.
All dates, IDs, and ARM results used by the test are synthetic fixtures.
"""
import argparse,copy,datetime as dt,importlib,json,pathlib,shutil,sys,tarfile,tempfile
def run(root):
    sys.path.insert(0,str(root))
    import repair_azure_schedule_general as x
    p=x.p
    sys.path.insert(0,str(root/"orchestration"))
    from test_orchestration import FakeRunner,config
    state=root/"state";state.mkdir(mode=0o700)
    cfg=config(state);cfg["cleanup_at"]="2030-01-01T00:10:06Z";cfg["expires_at"]="2030-01-01T00:30:06Z"
    job=x.validated_job("11111111-1111-4111-8111-111111111111")
    for invalid in ("missing","../jobs/x","00000000-0000-0000-0000-000000000000"):
        try:x.validated_job(invalid)
        except p.GateError:pass
        else:raise AssertionError("Invalid actual job UUID accepted")
    old=p.prepare(cfg,state);old_sha=p.digest_bytes(p.canonical(old))
    p.write_private(state/"owner-scope-approval.json",{"decision":"OWNER_APPROVED_EXACT_SCOPE","scope_sha256":old_sha})
    assert p.verify_scope_approved(cfg,state)==old
    files=x.patches(root);new=copy.deepcopy(old)
    for path,text in files.items():new["operator_bundle_sha256"][path.name]=p.digest_bytes(text.encode())
    new_sha=p.digest_bytes(p.canonical(new))
    receipt={"kind":x.KIND,"old_scope_sha256":old_sha,"new_scope_sha256":new_sha,
       "code_before":{k:old["operator_bundle_sha256"][k] for k in x.CHANGED},
       "code_after":{k:new["operator_bundle_sha256"][k] for k in x.CHANGED},
       "preflight_job_id":job,
       "schedule_utc":{n:t.strftime("%Y-%m-%dT%H:%M:%SZ") for n,t in x.schedules(cfg)}}
    p.write_private(state/"scope-review.original.json",old);p.write_private(state/"scope-repair-receipt.json",receipt)
    for path,text in files.items():x.atomic_file(path,text)
    x.atomic_file(state/"scope-review.json",json.dumps(new,sort_keys=True)+"\n")
    p=importlib.reload(p)
    assert p.verify_scope_approved(cfg,state)==new
    assert p.read_json(state/"owner-scope-approval.json")["scope_sha256"]==old_sha
    print("PASS original exact owner approval retained")
    expected=[("expiry-primary","2030-01-01T00:11:00Z"),("expiry-retry","2030-01-01T00:21:00Z")]
    assert [(n,t.strftime("%Y-%m-%dT%H:%M:%SZ")) for n,t in p.canonical_expiry_schedules(cfg)]==expected
    class Runner(FakeRunner):
        def __init__(self,c):super().__init__(c);self.offset=0
        def az(self,*args):
            if args[0]=="rest" and "--url" in args:
                url=args[args.index("--url")+1]
                if "/schedules/" in url:
                    name="expiry-primary" if "expiry-primary" in url else "expiry-retry"
                    when=dict(p.canonical_expiry_schedules(cfg))[name]+dt.timedelta(seconds=self.offset)
                    return json.dumps({"properties":{"isEnabled":True,"frequency":"OneTime","startTime":when.isoformat(),"nextRun":when.isoformat()}})
                if "/jobSchedules?" in url:return json.dumps({"value":[{"properties":{"schedule":{"name":n},"runbook":{"name":"expiry-cleanup"}}}for n,_ in expected]})
            return super().az(*args)
    r=Runner(cfg)
    raw={"result":"EMPTY_GROUP_READ_ONLY_VERIFIED","target":p.TARGET,"cleanup_at":cfg["cleanup_at"],"expires_at":cfg["expires_at"],
       "resource_count":0,"scope_sha256":new_sha,"deploy_principal_id":"22222222-2222-2222-2222-222222222222",
       "deploy_client_id":"33333333-3333-3333-3333-333333333333","cleanup_principal_id":"44444444-4444-4444-4444-444444444444",
       "preflight_job_id":job,"schedule_names":["expiry-primary","expiry-retry"],"runbook_preflight_sha256":new["runbook_preflight_sha256"],"runbook_cleanup_sha256":new["runbook_cleanup_sha256"]}
    p.controller_live(r,cfg,raw);p.write_private(state/"controller-verified.json",raw)
    assert p.verify_controller_receipt(cfg,state,new)==raw
    print("PASS exact enabled ceiling and actual synthetic job identity bound")
    for seconds in (-60,-1,1,60):
        r.offset=seconds
        try:p.controller_live(r,cfg,raw)
        except p.GateError:pass
        else:raise AssertionError("noncanonical schedule accepted")
    print("PASS ±1s and ±60s rejected")
    x.atomic_file(state/"controller-verified.json",json.dumps({**raw,"preflight_job_id":"99999999-9999-4999-8999-999999999999"}))
    try:p.verify_controller_receipt(cfg,state,new)
    except p.GateError:pass
    else:raise AssertionError("unbound job accepted")
    print("PASS different job UUID rejected")
    altered=copy.deepcopy(new);altered["config_sha256"]="0"*64
    x.atomic_file(state/"scope-review.json",json.dumps(altered))
    try:p.verify_scope_approved(cfg,state)
    except p.GateError:pass
    else:raise AssertionError("scope changed")
    print("PASS config drift rejected")
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--bootstrap-bundle",required=True,type=pathlib.Path)
    parser.add_argument("--repair-source",required=True,type=pathlib.Path)
    args=parser.parse_args()
    # Extract only to a new temporary folder; original private inputs untouched.
    with tempfile.TemporaryDirectory(prefix="schedule-repair-test-") as tmp:
        root=pathlib.Path(tmp)
        with tarfile.open(args.bootstrap_bundle) as archive:archive.extractall(root,filter="data")
        shutil.copyfile(args.repair_source,root/"repair_azure_schedule_general.py")
        run(root)
if __name__=="__main__":main()
