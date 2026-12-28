"""Offline regression for exact reviewed draft proof only; no cloud or GitHub access."""
import hashlib
import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest

HERE=pathlib.Path(__file__).resolve().parent
def module(provider):
    spec=importlib.util.spec_from_file_location('payload_'+provider,HERE/provider/'make_payload.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

class DraftSourceTest(unittest.TestCase):
    def check_provider(self,provider):
        mp=module(provider)
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);repo=root/'repo';repo.mkdir()
            def git(*args):
                return subprocess.check_output(['git','-C',str(repo),*args],text=True,stderr=subprocess.DEVNULL).strip()
            git('init');git('config','user.name','test');git('config','user.email','test@example.invalid')
            (repo/'seed').write_text('main');git('add','.');git('commit','-m','main');main=git('rev-parse','HEAD');git('update-ref','refs/remotes/origin/main',main)
            (repo/'seed').write_text('reviewed draft');git('add','.');git('commit','-m','draft');draft=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
            refs={n:{'ref':'private-artifact-'+n,'commit':draft,'tree':tree} for n in ('product','proof','harness')}
            for ref in refs.values():git('update-ref','refs/remotes/origin/'+ref['ref'],draft)
            folder=repo/'proof-pipeline';folder.mkdir()
            for f in mp.FILES:
                p=folder/(provider+'/run-guest-proof.sh' if f=='run-guest-proof.sh' else f);p.parent.mkdir(parents=True,exist_ok=True);p.write_text('fixture')
            proof_ref='refs/heads/proof/code-only-'+provider+'-647'
            default={'decision':'APPROVED_REVIEWED_SOURCE_ONLY','security_review':'APPROVED','source_refs':refs,'public_safe':True}
            reviewed={**default,'source_mode':'REVIEWED_DRAFT_PROOF_ONLY','history_review':'APPROVED_PUBLIC_SAFE'}
            def receipt(record):
                raw=json.dumps(record).encode()
                (folder/'source-refs.json').write_text(json.dumps(refs))
                (folder/'source-review.json').write_bytes(raw);git('add','.');git('commit','-m','receipt')
                return git('rev-parse','HEAD'),hashlib.sha256(raw).hexdigest()
            # The old receipt, even independently hash-pinned, still cannot build unmerged public code.
            h,digest=receipt(default)
            with self.assertRaises(subprocess.CalledProcessError):
                mp.build(repo,root/'old.tar.gz',h,public_safe=True,review_sha=digest)
            h,digest=receipt(reviewed)
            def verify(**overrides):
                params=dict(public_safe=True,approved_product_commit=draft,review_sha=digest,proof_ref=proof_ref,branch_check=lambda name,commit: name in {r['ref'] for r in refs.values()} and commit==draft)
                params.update(overrides)
                return mp.verify_source(repo,h,**params)
            self.assertEqual(verify(),refs)
            with self.assertRaises(ValueError):verify(proof_ref='refs/heads/main')
            with self.assertRaises(ValueError):verify(branch_check=lambda *_:False)
            with self.assertRaises(ValueError):verify(review_sha='0'*64)
            with self.assertRaises(ValueError):verify(public_safe=False)
            with self.assertRaises(ValueError):verify(approved_product_commit=main)
            self.assertTrue(mp.build(repo,root/'draft.tar.gz',h,public_safe=True,review_sha=digest,proof_ref=proof_ref))
            git('update-ref','refs/remotes/origin/private-artifact-harness',main)
            with self.assertRaises(ValueError):verify()
            git('update-ref','refs/remotes/origin/private-artifact-harness',draft)
            # Tree mismatch plus freshly blessed receipt still fails.
            refs['product']['tree']='0'*40
            h,digest=receipt(reviewed)
            with self.assertRaises((ValueError,subprocess.CalledProcessError)):verify()
    def test_aws(self):self.check_provider('aws')
    def test_azure(self):self.check_provider('azure')

if __name__=='__main__':unittest.main()
