"""Private Azure Automation runbook engine. No credentials in code or output.

Generate two immutable runbooks with their reviewed configuration embedded.
The read-only probe runs before allocation; the cleanup runbook refuses early,
wrong-scope, or unexpected-resource deletion. Actual Azure schedule not tested.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TARGET = "rag-ephemeral-code647"
REGION = "canadacentral"
API = "2021-04-01"
UTC = dt.timezone.utc

class GateError(RuntimeError):
    pass

def at(value):
    return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

def scope(sub):
    if not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", sub):
        raise GateError("Invalid approved subscription")
    return f"/subscriptions/{sub}/resourceGroups/{TARGET}"

def allowed_ids(sub):
    rg=scope(sub).lower()
    p=rg+"/providers/"
    return {
        p+"microsoft.network/virtualnetworks/"+TARGET+"-vnet",
        p+"microsoft.network/virtualnetworks/"+TARGET+"-vnet/subnets/runner",
        p+"microsoft.network/networksecuritygroups/"+TARGET+"-nsg",
        p+"microsoft.network/publicipaddresses/"+TARGET+"-ip",
        p+"microsoft.network/networkinterfaces/"+TARGET+"-nic",
        p+"microsoft.compute/virtualmachines/"+TARGET,
        p+"microsoft.compute/disks/"+TARGET+"-os",
        p+"microsoft.devtestlab/schedules/shutdown-computevm-"+TARGET,
    }

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise GateError("Redirect refused")

class Arm:
    def __init__(self):
        self.opener=urllib.request.build_opener(NoRedirect())
        endpoint=os.environ["IDENTITY_ENDPOINT"]
        header=os.environ["IDENTITY_HEADER"]
        # Only the Azure Automation injected local identity endpoint is used.
        url=endpoint+("&" if "?" in endpoint else "?")+urllib.parse.urlencode({
            "resource":"https://management.azure.com/",
            "api-version":"2019-08-01",
        })
        req=urllib.request.Request(url,headers={"X-IDENTITY-HEADER":header,"Metadata":"true"})
        with self.opener.open(req,timeout=20) as response:
            self.token=json.load(response)["access_token"]
    def call(self,method,path):
        if not path.startswith("/subscriptions/") or "://" in path:
            raise GateError("ARM scope refused")
        req=urllib.request.Request("https://management.azure.com"+path,
            headers={"Authorization":"Bearer "+self.token,"Accept":"application/json"},method=method)
        try:
            with self.opener.open(req,timeout=40) as response:
                data=response.read()
                return response.status,json.loads(data) if data else {}
        except urllib.error.HTTPError as exc:
            if exc.code==404:
                return 404,{}
            raise GateError("ARM request failed, HTTP "+str(exc.code)) from None

def inspect(arm,sub):
    expected=scope(sub)
    status,group=arm.call("GET",expected+"?api-version="+API)
    if status==404:
        return None,[]
    if status!=200 or group.get("id","").lower()!=expected.lower() or group.get("name","").lower()!=TARGET or group.get("location","").lower()!=REGION:
        raise GateError("Exact disposable resource group identity not verified")
    code,inventory=arm.call("GET",expected+"/resources?api-version="+API)
    if code!=200 or not isinstance(inventory.get("value"),list) or inventory.get("nextLink"):
        raise GateError("Complete resource inventory not proven")
    ids=[]
    for item in inventory["value"]:
        rid=item.get("id","").lower()
        if rid not in allowed_ids(sub):
            raise GateError("Unexpected resource in disposable group; manual review required")
        ids.append(rid)
    if len(ids)!=len(set(ids)):
        raise GateError("Duplicate resource inventory")
    return group,ids

def execute(arm,cfg,mode,now=None,sleep=time.sleep):
    current=(now or (lambda:dt.datetime.now(UTC)))()
    if cfg.get("target")!=TARGET or cfg.get("region")!=REGION:
        raise GateError("Unexpected fixed target")
    sub=cfg["subscription"]
    cutoff=at(cfg["cleanup_at"])
    expiry=at(cfg["expires_at"])
    if not dt.timedelta(minutes=10)<=expiry-cutoff<=dt.timedelta(minutes=30):
        raise GateError("Unsafe expiry relationship")
    group,ids=inspect(arm,sub)
    if mode=="preflight":
        if current>=cutoff or group is None or ids:
            raise GateError("Preflight needs live empty approved group before cutoff")
        return {"result":"EMPTY_GROUP_READ_ONLY_VERIFIED","target":TARGET,"cleanup_at":cfg["cleanup_at"],"expires_at":cfg["expires_at"],"resource_count":0}
    if mode!="cleanup" or current<cutoff:
        raise GateError("Cleanup before approved cutoff or unknown mode")
    if group is None:
        return {"result":"GROUP_ABSENT","target":TARGET}
    code,_=arm.call("DELETE",scope(sub)+"?api-version="+API)
    if code not in (200,202,204,404):
        raise GateError("Group deletion not accepted")
    # Bounded retry; a second independent scheduled job remains armed.
    for attempt in range(24):
        code,_=arm.call("GET",scope(sub)+"?api-version="+API)
        if code==404:
            return {"result":"GROUP_ABSENT","target":TARGET}
        if code!=200:
            raise GateError("Deletion status unavailable")
        sleep(15)
    raise GateError("Group deletion still not verified; independent retry/owner action required")

def embedded_run(config,mode):
    try:
        result=execute(Arm(),config,mode)
        print(json.dumps(result,sort_keys=True),flush=True)
    except GateError as exc:
        print("EXPIRY_CONTROLLER_FAILED: "+str(exc),file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        # Never echo URLs, token/header, account context or request exceptions.
        print("EXPIRY_CONTROLLER_FAILED: runtime or identity unavailable",file=sys.stderr)
        raise SystemExit(1) from None
