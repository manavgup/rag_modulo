"""Synthetic evidence fixtures deliberately not presented as cloud or UI proof."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import verify_annual_evidence as v
import collect_evidence as ce

SHA="a"*40
CONTROL="b"*40

def fixture(provider):
    documents=[dict(zip(("company","year","bytes","pages","sha256"),entry),filename=name)
               for name,entry in v.REPORTS.items()]
    browser={"status":"BROWSER_PASS_STORAGE_VERIFICATION_REQUIRED","provider":provider,
             "product_sha":SHA,"auth":{"real_userinfo_status":200,"negative_http_statuses":[401]*4},
             "documents":documents,"collections":[]}
    summary={"status":"STORAGE_AND_CITATION_PASS_TEARDOWN_REQUIRED","provider":provider,
             "product_sha":SHA,"collections":[]}
    for company in ("RBC","IBM"):
        group={"company":company,"id":"fixture-"+company,"vector_db_name":"fixture-db-"+company,
               "upload_http_status":200,"api_files":[],"ui_files":[],"uploads":[],"queries":[]}
        storage={"company":company,"files":[],"queries":3,"validated_citations":2}
        for d in [x for x in documents if x["company"]==company]:
            name=d["filename"];uid="fixture-id-"+name
            group["api_files"].append({"filename":name,"document_id":uid,"bytes":d["bytes"],"chunk_count":5})
            group["ui_files"].append({"filename":name,"document_id":uid,"chunk_count":5})
            group["uploads"].append({"filename":name,"document_id":uid})
            group["queries"].append({"filename":name,"browser_assertions":"PASS","http":200,"answer":"synthetic fixture answer","citations":[{"fixture":"not real"}]})
            storage["files"].append({"filename":name,"sha256":d["sha256"],"stored_vectors":5,"api_ui_count":5,"dimensions":1024})
        group["queries"].append({"filename":"cross-collection","browser_assertions":"PASS","http":200,"answer":"synthetic fixture abstention","citations":[]})
        browser["collections"].append(group);summary["collections"].append(storage)
    files={name:b"fixture only; not an image" for name in v.expected_screens()}
    files.update({"browser-results.json":json.dumps(browser).encode(),"independent-storage-summary.log":("ACTUAL_CLOUD_STORAGE_EVIDENCE "+json.dumps(summary)+"\n").encode(),"guest-exit.json":json.dumps({"actual_app_exit_code":0,"source_commit":CONTROL}).encode()})
    return files,browser,summary

class TestAnnual(unittest.TestCase):
    def test_both_provider_complete_contract(self):
        for provider in ("aws","azure"):
            files,_,_=fixture(provider)
            self.assertTrue(v.verify_members(files,provider,SHA,CONTROL))
            self.assertEqual(len(v.expected_screens()),15)
    def test_each_screenshot_missing_is_red(self):
        for provider in ("aws","azure"):
            files,_,_=fixture(provider)
            for name in v.expected_screens():
                with self.subTest(provider=provider,name=name),self.assertRaises(ValueError):
                    v.verify_members({k:x for k,x in files.items() if k!=name},provider,SHA,CONTROL)
    def test_wrong_source_duplicate_zero_or_count_mismatch_red(self):
        for mutate in (lambda b:b["documents"][0].update(sha256="0"*64),
                       lambda b:b["documents"][0].update(pages=1),
                       lambda b:b["collections"][0]["api_files"][0].update(chunk_count=0),
                       lambda b:b["collections"][0]["ui_files"][0].update(chunk_count=6),
                       lambda b:b["collections"][0]["queries"].pop(),
                       lambda b:b["collections"][0]["queries"][0].update(citations=[]),
                       lambda b:b["collections"][1].update(id=b["collections"][0]["id"])):
            files,browser,_=fixture("azure");mutate(browser);files["browser-results.json"]=json.dumps(browser).encode()
            with self.assertRaises(ValueError):v.verify_members(files,"azure",SHA,CONTROL)
    def test_storage_count_provider_citations_and_hash_mismatch_red(self):
        for mutate in (lambda s:s["collections"][0]["files"][0].update(stored_vectors=7,api_ui_count=7),
                       lambda s:s["collections"][0]["files"][0].update(dimensions=768),
                       lambda s:s["collections"][0]["files"][0].update(sha256="0"*64),
                       lambda s:s["collections"][0].update(validated_citations=1),
                       lambda s:s.update(provider="azure")):
            files,_,summary=fixture("aws");mutate(summary);files["independent-storage-summary.log"]=("ACTUAL_CLOUD_STORAGE_EVIDENCE "+json.dumps(summary)).encode()
            with self.assertRaises(ValueError):v.verify_members(files,"aws",SHA,CONTROL)
    def test_guest_collector_fails_with_incomplete_evidence_and_real_exit(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"RAG_CLOUD_PROVIDER":"aws"}):
            root=Path(d)
            (root/"source").mkdir();(root/"source/source-manifest.json").write_text(json.dumps({"refs":{"product":{"commit":SHA}}}))
            files,_,_=fixture("aws");del files["RBC-04-indexed-chunks.png"]
            ev=root/"runtime/evidence";ev.mkdir(parents=True)
            for name,data in files.items():
                if name=="guest-exit.json":continue
                # This is a PNG signature-only fixture to exercise file filtering.
                # It is not an actual screenshot and never leaves the test.
                (ev/name).write_bytes(b'\x89PNG\r\n\x1a\nfixture' if name.endswith(".png") else data)
            receipt=ce.collect({"source_commit":CONTROL,"payload_sha256":"c"*64},root,0)
            self.assertEqual(receipt["result"],"FAIL")
            record=v.read_members(root/"evidence.sanitized.tar.gz")
            self.assertEqual(json.loads(record["guest-exit.json"]),{"actual_app_exit_code":0,"source_commit":CONTROL,"evidence_validation":"FAILED"})
            self.assertFalse(v.verify_members(record,"aws",SHA,CONTROL,False))
if __name__=="__main__":unittest.main()
