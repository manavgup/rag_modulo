"""Synthetic offline contract for exact protected claims-only proof."""
import contextlib
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import cloud_codeonly_claims as c

SHA = "a" * 40
RUN = "123456"

def environment(provider):
    return {
        "PROVIDER": provider, "EXPECTED_SHA": SHA,
        "GITHUB_REPOSITORY": c.original.REPOSITORY,
        "GITHUB_REPOSITORY_ID": c.original.REPOSITORY_ID,
        "GITHUB_REPOSITORY_OWNER_ID": c.original.OWNER_ID,
        "GITHUB_REF": c.BRANCH[provider], "GITHUB_REF_TYPE": "branch",
        "GITHUB_EVENT_NAME": "push", "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SHA, "GITHUB_WORKFLOW_SHA": SHA,
        "GITHUB_WORKFLOW_REF": f"{c.original.REPOSITORY}/{c.WORKFLOW_PATH}@{c.BRANCH[provider]}",
        "GITHUB_RUN_ID": RUN, "PUSH_BEFORE": c.BASE, "PUSH_AFTER": SHA,
        "PUSH_FORCED": "false", "PUSH_CREATED": "false", "PUSH_DELETED": "false",
    }

def claims(provider, immutable=False):
    target = c.ENVIRONMENT[provider]
    prefix = "repo:manavgup@22166641/rag_modulo@796125713" if immutable else "repo:manavgup/rag_modulo"
    return {
        "iss": c.original.ISSUER, "aud": c.original.AUDIENCES[provider],
        "repository": c.original.REPOSITORY, "repository_id": c.original.REPOSITORY_ID,
        "repository_owner_id": c.original.OWNER_ID,
        "ref": c.BRANCH[provider], "ref_type": "branch", "event_name": "push",
        "environment": target, "workflow_ref": environment(provider)["GITHUB_WORKFLOW_REF"],
        "workflow_sha": SHA, "sha": SHA, "run_id": RUN, "run_attempt": "1",
        "sub": prefix + ":environment:" + target,
    }

class TestClaimsOnly(unittest.TestCase):
    def test_exact_provider_subject_forms_and_original_verifier_denies(self):
        for provider in c.ENVIRONMENT:
            for immutable in (False,True):
                claim=claims(provider,immutable)
                self.assertEqual(c.validate_claims(claim,provider,SHA,RUN), claim["sub"])
                with self.assertRaises(c.original.PreflightError):
                    c.original.validate_claims(claim,provider)

    def test_invalid_context_refuses_before_any_token_request(self):
        for provider in c.ENVIRONMENT:
            for key,value in (
                ("EXPECTED_SHA",""),("EXPECTED_SHA","b"*40),
                ("GITHUB_REPOSITORY","fork/rag_modulo"),("GITHUB_REPOSITORY_ID","1"),
                ("GITHUB_REPOSITORY_OWNER_ID","1"),("GITHUB_REF","refs/heads/main"),
                ("GITHUB_REF_TYPE","tag"),("GITHUB_EVENT_NAME","pull_request_target"),
                ("GITHUB_RUN_ATTEMPT","2"),("GITHUB_SHA","b"*40),
                ("GITHUB_WORKFLOW_SHA","b"*40),("GITHUB_WORKFLOW_REF","wrong"),
                ("GITHUB_RUN_ID",""),("PUSH_BEFORE","0"*40),("PUSH_AFTER","b"*40),
                ("PUSH_FORCED","true"),("PUSH_CREATED","true"),("PUSH_DELETED","true"),
                ("PROVIDER","other"),("RUNNER_DEBUG","1"),
            ):
                with self.subTest(provider=provider,key=key,value=value),patch.object(c.original,"get_claims",side_effect=AssertionError("token request forbidden")) as get:
                    with self.assertRaises(c.original.PreflightError):
                        c.run(environment(provider)|{key:value})
                    get.assert_not_called()

    def test_claim_drift_refused(self):
        for provider in c.ENVIRONMENT:
            for key,value in (
                ("iss","https://example.invalid"),("aud","wrong"),("repository","fork/rag_modulo"),
                ("repository_id","1"),("repository_owner_id","1"),("ref","refs/heads/main"),
                ("ref_type","tag"),("event_name","workflow_dispatch"),("environment","other"),
                ("workflow_ref","wrong"),("workflow_sha","b"*40),("sha","b"*40),
                ("run_id","456"),("run_attempt","2"),("sub","repo:manavgup/rag_modulo:environment:*"),
            ):
                with self.subTest(provider=provider,key=key),self.assertRaises(c.original.PreflightError):
                    c.validate_claims(claims(provider)|{key:value},provider,SHA,RUN)

    def test_actual_guard_shell_rejects_new_or_force_push(self):
        text=(ROOT/c.WORKFLOW_PATH).read_text()
        first=text.split("        run: |\n",1)[1].split("\n  aws:",1)[0]
        shell="\n".join(line.removeprefix("          ") for line in first.splitlines())
        for provider in c.ENVIRONMENT:
            base=os.environ.copy()|environment(provider)
            result=subprocess.run(["bash","-c",shell],env=base,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)
            for key,val in (("PUSH_CREATED","true"),("PUSH_FORCED","true"),("PUSH_DELETED","true"),("PUSH_BEFORE","0"*40),("GITHUB_REF","refs/heads/main"),("GITHUB_RUN_ATTEMPT","2")):
                result=subprocess.run(["bash","-c",shell],env=base|{key:val},capture_output=True)
                self.assertNotEqual(result.returncode,0)

    def test_public_output_allowlist_never_prints_raw_claims_or_calls_cloud(self):
        for provider in c.ENVIRONMENT:
            raw=claims(provider)|{"unexpected_secret_field":"raw-secret-fixture"}
            with patch.object(c.original,"get_claims",return_value=raw) as get,patch.object(c.original,"read_json",side_effect=AssertionError("cloud forbidden")):
                out=io.StringIO()
                with contextlib.redirect_stdout(out):
                    c.run(environment(provider))
                get.assert_called_once()
                result=out.getvalue()
                self.assertIn("CLAIMS_ONLY_VERIFIED",result)
                self.assertIn(raw["sub"],result)
                self.assertNotIn("raw-secret-fixture",result)

    def test_workflow_has_only_two_protected_token_jobs_and_no_provider_access(self):
        text=(ROOT/c.WORKFLOW_PATH).read_text()
        self.assertEqual(text.count("id-token: write"),2)
        self.assertEqual(text.count("environment: rag-cloud-codeonly-"),2)
        self.assertEqual(text.count("needs: guard"),2)
        self.assertNotIn("secrets.",text)
        self.assertNotIn("configure-aws-credentials",text)
        self.assertNotIn("Azure/login",text)
        self.assertNotIn("terraform",text.lower())
        self.assertIn("PUSH_CREATED",text)
        self.assertIn('PUSH_BEFORE" == '+c.BASE,text)
        self.assertEqual(text.count("vars.RAG_CLOUD_CODEONLY_CLAIMS_EXPECTED_SHA"),2)
        self.assertEqual(text.count("actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09"),2)

if __name__=="__main__":
    unittest.main()
