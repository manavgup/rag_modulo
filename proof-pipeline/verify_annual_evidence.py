"""Common strict, provider-independent acceptance receipt validation.

The caller must bind private evidence bytes to the actual guest receipt,
exact payload and source commit. This validates the delivered browser/storage
contract; it does not fabricate evidence or replace visual review.
"""
from __future__ import annotations
import json
from pathlib import Path
import re
import tarfile

# Exact complete originals; this is source metadata, not report content.
REPORTS = {
    "rbc-2024-full.pdf": ("RBC",2024,6464097,250,"c61ff9620a166aa8f3f3cb41efd87cc22e3161927dc7f09d0b6ce884dddd47a3"),
    "rbc-2025-full.pdf": ("RBC",2025,13863652,246,"a0e79381aea04b357ced6ed112c524ef102516631f62fe8860e2e6d0fbcfaecc"),
    "ibm-2024-full.pdf": ("IBM",2024,4421444,128,"54918aa92371de4691da903c1d7e4c60626134cf3679b5a0a6a4acb615793117"),
    "ibm-2025-full.pdf": ("IBM",2025,3644305,124,"2d31534fce2e7cc0a462ebaac864677a465bf0491c9871cd862586e1b0543114"),
}
COMPANIES={"RBC","IBM"}
STAGES=("01-created","02-full-originals-selected","03-uploaded","04-indexed-chunks")
PNG=re.compile(r'(?:01-authenticated-collections|(?:IBM|RBC)-(?:01-created|02-full-originals-selected|03-uploaded|04-indexed-chunks|(?:rbc|ibm)-20(?:24|25)-full\.pdf-answer|cross-collection-answer))\.png')
TEXT={"browser-results.json","independent-storage-summary.log","guest-exit.json"}
SECRET=re.compile(
    rb'(?i)(?:-----BEGIN [A-Z ]*'
    rb'PRIVATE KEY-----|\bBearer\s+[A-Za-z0-9_.-]{20,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}|"access_token"\s*:\s*"[^" ]+"|"refresh_token"\s*:\s*"[^" ]+")')
MAX=128*1024*1024


def require(ok,message):
    if not ok:raise ValueError(message)


def keyed(rows,key,expected):
    require(isinstance(rows,list) and len(rows)==len(expected),"Missing/duplicate evidence records")
    result={x[key]:x for x in rows}
    require(set(result)==set(expected),"Unexpected evidence keys")
    return result


def expected_screens():
    required={"01-authenticated-collections.png"}
    for company in COMPANIES:
        required|={f"{company}-{stage}.png" for stage in STAGES}
        required|={f"{company}-{name}-answer.png" for name,v in REPORTS.items() if v[0]==company}
        required.add(f"{company}-cross-collection-answer.png")
    return required


def read_members(path):
    files={};total=0
    with tarfile.open(path,"r:gz") as archive:
        for item in archive:
            name=item.name;total+=item.size
            require(len(files)<40 and total<=MAX and item.isfile() and name not in files and (name in TEXT or name in expected_screens()) and 0<item.size<=32*1024*1024,"Unsafe evidence archive member or size")
            data=archive.extractfile(item).read()
            require(len(data)==item.size,"Truncated private evidence")
            require(not SECRET.search(data) if name in TEXT else data.startswith(b'\x89PNG\r\n\x1a\n'),"Invalid or secret evidence member")
            files[name]=data
    return files


def count(value):
    return type(value) is int and value>1


def verify_members(files,provider,product,source_commit,passed=True):
    require(provider in ("aws","azure") and re.fullmatch("[0-9a-f]{40}",product) and re.fullmatch("[0-9a-f]{40}",source_commit),"Exact proof provider/source required")
    require("guest-exit.json" in files,"Missing actual guest exit")
    exit_value=json.loads(files["guest-exit.json"])
    require(exit_value.get("source_commit")==source_commit and type(exit_value.get("actual_app_exit_code")) is int,"Guest exit source/code mismatch")
    if not passed:
        require(exit_value["actual_app_exit_code"]!=0 or exit_value.get("evidence_validation")=="FAILED","Failed receipt omitted actual failure reason")
        return False
    require(exit_value=={"actual_app_exit_code":0,"source_commit":source_commit},"App actual exit nonzero")
    require(TEXT<=set(files) and expected_screens()<=set(files),"Required actual UI screenshots and storage logs missing")
    browser=json.loads(files["browser-results.json"])
    require(browser["status"]=="BROWSER_PASS_STORAGE_VERIFICATION_REQUIRED" and browser["provider"]==provider and browser["product_sha"]==product,"Browser proof provider/product/status mismatch")
    auth=browser["auth"];denied=auth["negative_http_statuses"]
    require(auth["real_userinfo_status"]==200 and len(denied)==4 and all(x in (401,403) for x in denied),"Actual authenticated browser controls incomplete")
    documents=keyed(browser["documents"],"filename",REPORTS)
    for name,doc in documents.items():
        require((doc["company"],doc["year"],doc["bytes"],doc["pages"],doc["sha256"])==REPORTS[name],"Full original document metadata mismatch")
    groups=keyed(browser["collections"],"company",COMPANIES)
    require(len({g["id"] for g in groups.values()})==2 and len({g["vector_db_name"] for g in groups.values()})==2,"Separate actual relational/vector collections required")
    source_ids=set();browser_counts={};citation_counts={}
    for company,row in groups.items():
        names={n for n,v in REPORTS.items() if v[0]==company}
        require(row["upload_http_status"]==200,"Actual UI upload not successful")
        api=keyed(row["api_files"],"filename",names);ui=keyed(row["ui_files"],"filename",names);uploads=keyed(row["uploads"],"filename",names)
        browser_counts[company]={}
        for name,a in api.items():
            u=ui[name]; up=uploads[name];cid=a["document_id"]
            require(cid==u["document_id"]==up["document_id"] and bool(cid) and cid not in source_ids,"Actual document identities not distinct/consistent")
            source_ids.add(cid)
            require(a["bytes"]==REPORTS[name][2] and count(a["chunk_count"]) and a["chunk_count"]==u["chunk_count"],"Full UI/API indexed chunk counts do not match")
            browser_counts[company][name]=a["chunk_count"]
        queries=keyed(row["queries"],"filename",names|{"cross-collection"})
        for filename,q in queries.items():
            require(q["browser_assertions"]=="PASS" and q["http"] in (200,201) and isinstance(q["answer"],str) and q["answer"].strip() and isinstance(q["citations"],list),"Actual answer assertion or citation evidence missing")
            if filename in names:require(q["citations"],"Answerable query has no citations")
        citation_counts[company]=sum(len(q["citations"]) for q in queries.values())
    prefix="ACTUAL_CLOUD_STORAGE_EVIDENCE "
    rows=[json.loads(line[len(prefix):]) for line in files["independent-storage-summary.log"].decode().splitlines() if line.startswith(prefix)]
    require(len(rows)==1,"Independent storage result missing or duplicated")
    storage=rows[0]
    require(storage["status"]=="STORAGE_AND_CITATION_PASS_TEARDOWN_REQUIRED" and storage["product_sha"]==product and storage["provider"]==provider,"Independent storage proof source/provider mismatch")
    for company,g in keyed(storage["collections"],"company",COMPANIES).items():
        counts=browser_counts[company]
        require(g["queries"]==3 and g["validated_citations"]==citation_counts[company] and g["validated_citations"]>0,"Independent citation verification incomplete")
        for name,f in keyed(g["files"],"filename",counts).items():
            require(count(f["stored_vectors"]) and f["stored_vectors"]==f["api_ui_count"]==counts[name] and f["dimensions"]==1024 and f["sha256"]==REPORTS[name][4],"Independent stored vectors or full source mismatch")
    return True


def verify_archive(path,provider,product,source_commit,passed=True):
    return verify_members(read_members(path),provider,product,source_commit,passed)
