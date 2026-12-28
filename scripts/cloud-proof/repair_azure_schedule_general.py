"""One-off exact approved Azure schedule rounding repair. Not a bootstrap rerun.
Run outside orchestration/ so prior owner scope bundle verification is unchanged.
Default read-only preview. Explicit execute changes ONLY the two existing schedules
and local receipt/validator files, after all actual guard/role/code evidence matches.
"""
import argparse, copy, datetime as dt, hashlib, json, os, pathlib, re, sys, uuid
ROOT=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"orchestration"))
import proof_orchestrator as p
import azure_blob_state as state_blob
from expiry_controller import scope,at,allowed_ids,GateError

KIND="AZURE_ONE_TIME_MINUTE_CEILING_SCOPE_UNCHANGED"
CHANGED={"proof_orchestrator.py","owner_bootstrap.py"}

def ceiling(t):
    rounded=t.replace(second=0,microsecond=0)
    return rounded if rounded==t else rounded+dt.timedelta(minutes=1)
def schedules(c):
    result=(("expiry-primary",ceiling(at(c["cleanup_at"]))),("expiry-retry",ceiling(at(c["expires_at"])-dt.timedelta(minutes=10))))
    p.check(at(c["cleanup_at"])<=result[0][1]<result[1][1]<at(c["expires_at"]),"Unsafe ceiling schedule")
    return result
def validated_job(value):
    p.check(isinstance(value,str) and re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",value) is not None,"Actual preflight job UUID required")
    parsed=uuid.UUID(value)
    p.check(parsed.int!=0,"Actual nonzero preflight job UUID required")
    return str(parsed)
def exact_config(c):
    p.check(c["target"]==p.TARGET and c["guard_group"]==p.GUARD and c["automation"]==p.AUTOMATION and c["region"]==p.REGION,"Not the approved interrupted proof scope")
    p.check(c["state_mode"]=="remote-blob" and state_blob.new_guard_storage(c),"Exact approved dedicated guard storage required")
    p.check(at(c["expires_at"])-at(c["cleanup_at"])==dt.timedelta(minutes=20),"Original approved cleanup reserve mismatch")
    schedules(c)


def strict_roles(r,c,state,dp,cp,prefix):
    target=scope(c["subscription"]); sub=c["subscription"]
    expected={dp:{("RAG-Proof-Deploy-oidc647",target.lower()),("RAG-Proof-GuardReader-oidc647",prefix.lower()),("Storage Blob Data Contributor",state_blob.storage_scope(c).lower())},cp:{("RAG-Proof-Cleanup-oidc647",target.lower())}}
    for principal,wanted in expected.items():
        rows=r.az_json("role","assignment","list","--assignee",principal,"--all","--subscription",sub)
        actual={(x["roleDefinitionName"],x["scope"].lower()) for x in rows if x.get("principalId","").lower()==principal.lower()}
        p.check(actual==wanted,"Unexpected actual scoped role assignments")
    for name in ("RAG-Proof-Deploy-oidc647","RAG-Proof-Cleanup-oidc647","RAG-Proof-GuardReader-oidc647"):
        local=p.read_json(state/(name+".json"))
        rows=r.az_json("role","definition","list","--name",name,"--subscription",sub)
        p.check(len(rows)==1,"Expected exact custom role definition absent")
        row=rows[0]
        p.check(row.get("roleName")==name and set(x.lower() for x in row["assignableScopes"])==set(x.lower() for x in local["AssignableScopes"]),"Custom role scope mismatch")
        perms=row["permissions"]
        p.check(len(perms)==1,"Unexpected permission blocks")
        for a,b in (("actions","Actions"),("notActions","NotActions"),("dataActions","DataActions"),("notDataActions","NotDataActions")):
            p.check(set(x.lower() for x in perms[0].get(a,[]))==set(x.lower() for x in local[b]),"Actual role permission drift")

def replaced(text,old,new):
    p.check(text.count(old)==1,"Original reviewed source expected exactly once")
    return text.replace(old,new,1)

def patches(root):
    pp=root/"orchestration/proof_orchestrator.py";bp=root/"orchestration/owner_bootstrap.py"
    old=pp.read_text();oldb=bp.read_text()
    new=replaced(old,'def controller_live(r,c,raw):','''def canonical_expiry_schedules(c):
    def ceiling_minute(t):
        floor=t.replace(second=0,microsecond=0)
        return floor if floor==t else floor+dt.timedelta(minutes=1)
    values=(("expiry-primary",ceiling_minute(at(c["cleanup_at"]))),("expiry-retry",ceiling_minute(at(c["expires_at"])-dt.timedelta(minutes=10))))
    check(at(c["cleanup_at"])<=values[0][1]<values[1][1]<at(c["expires_at"]),"Unsafe canonical expiry schedule")
    return values
def controller_live(r,c,raw):''')
    new=replaced(new,'for n,when in (("expiry-primary",at(c["cleanup_at"])),("expiry-retry",at(c["expires_at"])-dt.timedelta(minutes=10))):','for n,when in canonical_expiry_schedules(c):')
    new=replaced(new,'check(props["isEnabled"] is True and props["frequency"]=="OneTime" and abs((start-when).total_seconds())<1,"Cleanup schedule not active/exact")','''next_run=dt.datetime.fromisoformat(props["nextRun"].replace("Z","+00:00"))
        check(props["isEnabled"] is True and props["frequency"]=="OneTime" and start==when and next_run==when,"Cleanup schedule not active/exact canonical ceiling")''')
    new=replaced(new,'check(approval=={"decision":"OWNER_APPROVED_EXACT_SCOPE","scope_sha256":digest_bytes(canonical(r))},"Exact owner scope approval missing")','''if approval!={"decision":"OWNER_APPROVED_EXACT_SCOPE","scope_sha256":digest_bytes(canonical(r))}:
        original=read_json(state/"scope-review.original.json")
        repair=read_json(state/"scope-repair-receipt.json")
        original_sha=digest_bytes(canonical(original)); revised_sha=digest_bytes(canonical(r))
        check(approval=={"decision":"OWNER_APPROVED_EXACT_SCOPE","scope_sha256":original_sha},"Original exact owner scope approval missing")
        check(repair["kind"]=="AZURE_ONE_TIME_MINUTE_CEILING_SCOPE_UNCHANGED" and repair["old_scope_sha256"]==original_sha and repair["new_scope_sha256"]==revised_sha,"Scope repair chain mismatch")
        check({k:v for k,v in original.items() if k!="operator_bundle_sha256"}=={k:v for k,v in r.items() if k!="operator_bundle_sha256"},"Scope changed beyond validator code")
        before=original["operator_bundle_sha256"];after=r["operator_bundle_sha256"]
        changed={k for k in before if before[k]!=after.get(k)}
        check(set(before)==set(after) and changed=={"proof_orchestrator.py","owner_bootstrap.py"} and repair["code_before"]=={k:before[k] for k in changed} and repair["code_after"]=={k:after[k] for k in changed},"Unexpected schedule repair code change")
        check(re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",repair["preflight_job_id"]) is not None and repair["schedule_utc"]=={n:t.strftime("%Y-%m-%dT%H:%M:%SZ") for n,t in canonical_expiry_schedules(c)},"Schedule repair identity mismatch")''')
    new=replaced(new,'    check(raw["schedule_names"]==["expiry-primary","expiry-retry"],"Both independent schedule links required")','''    check(raw["schedule_names"]==["expiry-primary","expiry-retry"],"Both independent schedule links required")
    if (state/"scope-repair-receipt.json").exists():
        check(raw["preflight_job_id"]==read_json(state/"scope-repair-receipt.json")["preflight_job_id"],"Repaired actual preflight job identity mismatch")''')
    newb=replaced(oldb,'    controller_live,','    controller_live, canonical_expiry_schedules,')
    newb=replaced(newb,'schedules=(("expiry-primary",at(c["cleanup_at"])),("expiry-retry",at(c["expires_at"])-dt.timedelta(minutes=10)))','schedules=canonical_expiry_schedules(c)')
    compile(new,str(pp),"exec");compile(newb,str(bp),"exec")
    return {pp:new,bp:newb}

def atomic_file(path,content):
    temp=path.with_name(path.name+".repair-tmp")
    fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"w") as f:f.write(content)
    os.replace(temp,path)

def repair(r,c,state,preflight_job_id,execute=False):
    job_id=validated_job(preflight_job_id)
    exact_config(c)
    old=p.verify_scope_approved(c,state)
    p.check(not (state/"controller-verified.json").exists() and not (state/"scope-review.original.json").exists() and not (state/"scope-repair-receipt.json").exists(),"Repair already attempted or receipt exists; inspect manually")
    p.check(dt.datetime.now(dt.timezone.utc)<at(c["cleanup_at"])-dt.timedelta(minutes=30),"Insufficient time")
    p.check_identity(r,c)
    p.check(r.az_json("account","show").get("user",{}).get("type")=="user","Actual owner context required")
    p.empty_group(r,c);state_blob.check_owner_storage(r,c)
    sub=c["subscription"];guard=f"/subscriptions/{sub}/resourceGroups/{p.GUARD}"
    prefix=guard+"/providers/Microsoft.Automation/automationAccounts/"+p.AUTOMATION
    def rest(method,tail,body=None):
        args=["rest","--method",method,"--url","https://management.azure.com"+prefix+tail+"?api-version="+p.AUTO_API]
        if body is not None:args.extend(["--body",json.dumps(body,separators=(",",":"))])
        return r.az(*args)
    def get(tail):return json.loads(rest("get",tail))
    group=r.az_json("group","show","--name",p.GUARD,"--subscription",sub)
    p.check(group["id"].lower()==guard.lower() and group["location"]==p.REGION,"Guard group identity mismatch")
    account=get("")
    p.check(account["id"].lower()==prefix.lower() and account["location"]==p.REGION and account["identity"]["type"]=="SystemAssigned","Actual guard Automation account mismatch")
    cp=account["identity"]["principalId"]
    deploy=r.az_json("identity","show","--name",p.DEPLOY,"--resource-group",p.GUARD,"--subscription",sub)
    dp=deploy["principalId"];dc=deploy["clientId"]
    p.check(deploy["id"].lower()==(guard+"/providers/Microsoft.ManagedIdentity/userAssignedIdentities/"+p.DEPLOY).lower() and dp!=cp and dc!=cp,"Actual deploy identity mismatch")
    fed=r.az_json("identity","federated-credential","list","--identity-name",p.DEPLOY,"--resource-group",p.GUARD,"--subscription",sub)
    p.check(len(fed)==1 and fed[0]["name"]=="protected-proof-only" and fed[0]["issuer"]=="https://token.actions.githubusercontent.com" and fed[0]["subject"]==c["verified_deploy_subject"] and fed[0]["audiences"]==["api://AzureADTokenExchange"],"Actual deploy federation drift")
    strict_roles(r,c,state,dp,cp,prefix)
    for local,name in (("preflight","expiry-preflight"),("cleanup","expiry-cleanup")):
        info=get("/runbooks/"+name)
        p.check(info["properties"]["state"]=="Published","Actual runbook not published")
        content=rest("get","/runbooks/"+name+"/content")
        try:
            x=json.loads(content)
            if isinstance(x,str):content=x
        except (TypeError,ValueError):pass
        p.check(p.digest_bytes(content.encode())==old["runbook_"+local+"_sha256"],"Actual runbook content mismatch")
    job=get("/jobs/"+job_id)
    p.check(job["properties"]["status"]=="Completed" and job["properties"]["runbook"]["name"]=="expiry-preflight","Actual independent job not completed")
    result=json.loads(rest("get","/jobs/"+job_id+"/output").strip())
    if isinstance(result,str):result=json.loads(result)
    p.check(result=={"result":"EMPTY_GROUP_READ_ONLY_VERIFIED","target":p.TARGET,"cleanup_at":c["cleanup_at"],"expires_at":c["expires_at"],"resource_count":0},"Actual read-only preflight output mismatch")
    names={n for n,_ in schedules(c)}
    def links():
        ob=get("/jobSchedules")
        p.check(not ob.get("nextLink"),"Job schedule list incomplete")
        rows=ob["value"]
        matches=[x for x in rows if x["properties"]["runbook"]["name"]=="expiry-cleanup"]
        p.check(len(matches)==2 and {x["properties"]["schedule"]["name"] for x in matches}==names,"Exact two independent cleanup links not proven")
        return {x["properties"]["schedule"]["name"]:x["id"].lower() for x in matches}
    before_links=links()
    for n,when in schedules(c):
        props=get("/schedules/"+n)["properties"]
        prior=(at(c["cleanup_at"]) if n=="expiry-primary" else at(c["expires_at"])-dt.timedelta(minutes=10)).replace(second=0,microsecond=0)
        start=dt.datetime.fromisoformat(props["startTime"].replace("Z","+00:00"))
        next_run=dt.datetime.fromisoformat(props["nextRun"].replace("Z","+00:00"))
        p.check(props["isEnabled"] is True and props["frequency"]=="OneTime" and start in (prior,when) and next_run==start,"Unexpected prior schedule; refuse repair")
    files=patches(ROOT)
    if not execute:
        print("READ-ONLY VERIFIED: exact guard, roles, runbooks, completed empty-group job and two existing links. Would PUT only exact provider-canonical ceiling-minute schedules.")
        return
    for n,when in schedules(c):
        rest("put","/schedules/"+n,{"properties":{"description":"Exact RG expiry cleanup","startTime":when.isoformat(),"frequency":"OneTime","timeZone":"UTC","interval":1}})
        props=get("/schedules/"+n)["properties"]
        p.check(props["isEnabled"] is True and props["frequency"]=="OneTime" and dt.datetime.fromisoformat(props["startTime"].replace("Z","+00:00"))==when and dt.datetime.fromisoformat(props["nextRun"].replace("Z","+00:00"))==when,"Actual corrected schedule readback failed")
    p.check(links()==before_links,"Schedule linkage changed; no receipt")
    # Record original exact approval unchanged; only two vetted code hashes differ.
    new=copy.deepcopy(old)
    for path,content in files.items():new["operator_bundle_sha256"][path.name]=p.digest_bytes(content.encode())
    p.check({k for k in old["operator_bundle_sha256"] if old["operator_bundle_sha256"][k]!=new["operator_bundle_sha256"][k]}==CHANGED,"Unexpected local patch scope")
    original_sha=p.digest_bytes(p.canonical(old));new_sha=p.digest_bytes(p.canonical(new))
    repair_receipt={"kind":KIND,"old_scope_sha256":original_sha,"new_scope_sha256":new_sha,
        "code_before":{k:old["operator_bundle_sha256"][k] for k in CHANGED},"code_after":{k:new["operator_bundle_sha256"][k] for k in CHANGED},
        "preflight_job_id":job_id,"schedule_utc":{n:t.strftime("%Y-%m-%dT%H:%M:%SZ") for n,t in schedules(c)}}
    p.write_private(state/"scope-review.original.json",old);p.write_private(state/"scope-repair-receipt.json",repair_receipt)
    for path,content in files.items():atomic_file(path,content)
    atomic_file(state/"scope-review.json",json.dumps(new,indent=2,sort_keys=True)+"\n")
    # Reload exact revised validator and re-read actual controller, not synthetic receipt.
    import importlib
    q=importlib.reload(p)
    checked=q.verify_scope_approved(c,state)
    raw={**result,"scope_sha256":q.digest_bytes(q.canonical(checked)),"deploy_principal_id":dp,"deploy_client_id":dc,"cleanup_principal_id":cp,"preflight_job_id":job_id,"schedule_names":["expiry-primary","expiry-retry"],"runbook_preflight_sha256":checked["runbook_preflight_sha256"],"runbook_cleanup_sha256":checked["runbook_cleanup_sha256"]}
    q.controller_live(r,c,raw)
    q.write_private(state/"controller-verified.json",raw)
    print("REPAIRED AND VERIFIED: both exact armed schedules, original approval unchanged, controller receipt now valid. No VM allocation.")

def main():
    parser=argparse.ArgumentParser();parser.add_argument("--config",required=True);parser.add_argument("--preflight-job-id",required=True);parser.add_argument("--execute-owner-approved-repair",action="store_true")
    a=parser.parse_args()
    try:
        c=p.read_json(a.config);state=p.secure_dir(c["state_dir"]);repair(p.Runner(),c,state,a.preflight_job_id,a.execute_owner_approved_repair)
    except (GateError,OSError,ValueError,KeyError,TypeError) as exc:
        print("REPAIR_BLOCKED: "+(str(exc) if isinstance(exc,GateError) else "actual metadata missing or unavailable"),file=sys.stderr)
        print("No allocation. Inspect exact existing schedules/links. Do not rerun bootstrap or blindly delete.",file=sys.stderr);return 1
    return 0
if __name__=="__main__":raise SystemExit(main())
