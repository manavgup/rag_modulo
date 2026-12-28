"""Proof-only guest byte transport. VM identity is data-plane-only; no Azure CLI or credentials.
The private workflow generates immutable payload and reviewed guest command from Git commit.
No calls occur at import time. This candidate is offline tested only.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import pathlib
import re
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

MAX_PAYLOAD=128*1024*1024
MAX_EVIDENCE=128*1024*1024
IMDS="http://169.254.169.254/metadata/identity/oauth2/token"
VERSION="2023-11-03"
HEX=re.compile(r"[0-9a-f]{64}")
UUID=re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
ACCOUNT=re.compile(r"ragproof[a-f0-9]{14}")
COMMIT=re.compile(r"[0-9a-f]{40}")

class GateError(RuntimeError):pass

def require(ok,message):
    if not ok:raise GateError(message)

def validate(config,now=None):
    now=now or datetime.now(timezone.utc)
    require(set(config)=={"account","client_id","payload_sha256","source_commit","lease_end","work_deadline"},"Unexpected guest config fields")
    require(ACCOUNT.fullmatch(config["account"]) and UUID.fullmatch(config["client_id"]) and HEX.fullmatch(config["payload_sha256"]) and COMMIT.fullmatch(config["source_commit"]),"Invalid fixed guest identifiers")
    lease=datetime.fromisoformat(config["lease_end"]);deadline=datetime.fromisoformat(config["work_deadline"])
    require(0<(deadline-now).total_seconds()<=9000 and 1800<=(lease-deadline).total_seconds()<=2400 and (lease-now).total_seconds()<=10800,"Invalid three-hour bounded guest time window")
    return deadline

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))

def request_token(config,open_url):
    query=urllib.parse.urlencode({"api-version":"2018-02-01","resource":"https://storage.azure.com/","client_id":config["client_id"]})
    req=urllib.request.Request(IMDS+"?"+query,headers={"Metadata":"true"})
    with open_url(req,timeout=10) as response:
        raw=response.read(64*1024)
    value=json.loads(raw)
    token=value.get("access_token","")
    require(isinstance(token,str) and len(token)>30 and "\n" not in token and "\r" not in token and value.get("token_type","").lower()=="bearer","Invalid managed identity token response")
    return token

def payload_name(c):return f"payload-{c['source_commit']}-{c['payload_sha256']}.tar.gz"

def blob_url(c,container,name):
    require(container in {"ragproof-payload","ragproof-evidence"},"Unexpected guest data container")
    require(re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,150}",name),"Unexpected blob key")
    return f"https://{c['account']}.blob.core.windows.net/{container}/{name}"

def fetch(c,destination,open_url):
    token=request_token(c,open_url)
    req=urllib.request.Request(blob_url(c,"ragproof-payload",payload_name(c)),headers={"Authorization":"Bearer "+token,"x-ms-version":VERSION})
    require(not destination.exists(),"Payload already exists; no retry overwrites")
    hasher=hashlib.sha256();count=0
    partial=destination.with_suffix(".partial")
    fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try:
        with os.fdopen(fd,"wb") as out,open_url(req,timeout=90) as response:
            while True:
                chunk=response.read(1024*1024)
                if not chunk:break
                count+=len(chunk);require(count<=MAX_PAYLOAD,"Payload exceeded limit")
                hasher.update(chunk);out.write(chunk)
        require(count>0 and hasher.hexdigest()==c["payload_sha256"],"Private payload checksum mismatch")
        os.link(partial,destination)
    finally:
        partial.unlink()

def unpack(path,destination):
    require(not destination.exists(),"Destination already exists")
    with tarfile.open(path,"r:gz") as archive:
        members=archive.getmembers();seen=set();size=0
        require(len(members)<=20000,"Archive member count exceeded")
        for item in members:
            p=pathlib.PurePosixPath(item.name)
            require(not p.is_absolute() and ".." not in p.parts and (item.isfile() or item.isdir()),"Unsafe payload member")
            if not p.parts:
                require(item.isdir(),"Invalid archive root");continue
            require(p not in seen,"Duplicate payload member")
            seen.add(p);size+=item.size
            require(size<=512*1024*1024,"Payload expansion exceeded")
        destination.mkdir(mode=0o700)
        for item in members:
            p=pathlib.PurePosixPath(item.name)
            if not p.parts:continue
            target=destination.joinpath(*p.parts)
            if item.isdir():target.mkdir(mode=0o700,parents=True,exist_ok=True);continue
            target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            src=archive.extractfile(item);require(src is not None,"Unreadable payload member")
            with os.fdopen(fd,"wb") as out:
                while True:
                    chunk=src.read(1024*1024)
                    if not chunk:break
                    out.write(chunk)

def publish(c,receipt,open_url):
    # Only a strictly selected evidence receipt and explicitly collected redacted bundle.
    require(set(receipt)=={"source_commit","payload_sha256","result","evidence_sha256","evidence_bytes"},"Unexpected receipt fields")
    require(receipt["source_commit"]==c["source_commit"] and receipt["payload_sha256"]==c["payload_sha256"] and receipt["result"] in {"PASS","FAIL"},"Invalid guest proof receipt")
    require(HEX.fullmatch(receipt["evidence_sha256"]) and type(receipt["evidence_bytes"]) is int and 0<receipt["evidence_bytes"]<=MAX_EVIDENCE,"Invalid evidence digest or bound")
    blob=f"receipt-{c['source_commit']}-{c['payload_sha256']}.json"
    put(c,blob,json.dumps(receipt,separators=(",",":"),sort_keys=True).encode(),open_url)

def put(c,name,content,open_url):
    require(len(content)<=MAX_EVIDENCE and len(content)>0,"Evidence size outside limit")
    require(name in {f"receipt-{c['source_commit']}-{c['payload_sha256']}.json",f"evidence-{c['source_commit']}-{c['payload_sha256']}.tar.gz"},"Unexpected evidence object")
    token=request_token(c,open_url)
    req=urllib.request.Request(blob_url(c,"ragproof-evidence",name),data=content,method="PUT",headers={"Authorization":"Bearer "+token,"x-ms-version":VERSION,"x-ms-blob-type":"BlockBlob","If-None-Match":"*"})
    with open_url(req,timeout=90) as out:require(out.status==201,"Evidence write not confirmed")

def main():
    p=argparse.ArgumentParser();p.add_argument("mode",choices=["fetch","publish"]);p.add_argument("--config",required=True);p.add_argument("--work",required=True);a=p.parse_args()
    try:
        c=json.loads(pathlib.Path(a.config).read_text());validate(c);os.umask(0o077)
        work=pathlib.Path(a.work).resolve(strict=True)
        require(work.is_dir() and not pathlib.Path(a.work).is_symlink() and work.stat().st_uid==os.getuid() and work.stat().st_mode&0o077==0,"Private owner workdir required")
        op=opener().open
        if a.mode=="fetch":
            archive=work/"payload.tar.gz";fetch(c,archive,op);unpack(archive,work/"source")
            print("Exact private commit payload received and checksum verified.")
        else:
            # Only reviewed app acceptance program creates these two outputs. No arbitrary logs.
            evidence=work/"evidence.sanitized.tar.gz";receipt=json.loads((work/"receipt.sanitized.json").read_text())
            require(evidence.is_file() and not evidence.is_symlink() and evidence.stat().st_size<=MAX_EVIDENCE,"Missing bounded sanitized evidence")
            data=evidence.read_bytes();require(hashlib.sha256(data).hexdigest()==receipt["evidence_sha256"] and len(data)==receipt["evidence_bytes"],"Sanitized evidence receipt mismatch")
            put(c,f"evidence-{c['source_commit']}-{c['payload_sha256']}.tar.gz",data,op)
            publish(c,receipt,op);print("Sanitized proof receipt written; no credential or raw log output.")
        return 0
    except (GateError, OSError, ValueError, KeyError, TypeError, urllib.error.URLError, tarfile.TarError):
        print("GUEST_PROOF_BLOCKED (private details omitted)",file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
