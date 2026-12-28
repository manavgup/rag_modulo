"""Actual local Git repository + both provider paths. Synthetic source, no cloud APIs."""
import hashlib,json,os,pathlib,shutil,subprocess,sys,tarfile,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parent

def call(*a,env=None,check=True):return subprocess.run(a,capture_output=True,text=True,env=env,check=check,timeout=90)
def sha(data):return hashlib.sha256(data).hexdigest()

class TestCombined(unittest.TestCase):
    def test_provider_entrypoints_unconfigured_fail(self):
        env={'PATH':os.environ['PATH'],'PYTHONOPTIMIZE':'1'}
        for provider,phase in [('azure','plan'),('aws','plan')]:
            p=call(sys.executable,str(ROOT/'proof-pipeline'/provider/'pipeline.py'),phase,env=env,check=False)
            self.assertNotEqual(p.returncode,0);self.assertNotIn('ModuleNotFoundError',p.stderr);self.assertNotIn('ImportError',p.stderr)
    def test_actual_git_payloads_raw_crlf_hash_and_restore(self):
        with tempfile.TemporaryDirectory(prefix='rag-combined-test-') as td:
            d=pathlib.Path(td);repo=d/'repo';repo.mkdir()
            def git(*a):return call('git','-C',str(repo),*a).stdout.strip()
            git('init');git('config','user.email','test@example.invalid');git('config','user.name','test');git('config','core.autocrlf','false')
            (repo/'synthetic-product.txt').write_text('Reviewed synthetic source only');git('add','.');git('commit','-m','synthetic merged source');source=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}');git('update-ref','refs/remotes/origin/main',source)
            shutil.copytree(ROOT/'proof-pipeline',repo/'proof-pipeline',ignore=shutil.ignore_patterns('__pycache__'));shutil.copytree(ROOT/'.github',repo/'.github')
            refs={name:{'ref':'private-artifact-'+name,'commit':source,'tree':tree} for name in ('product','proof','harness')}
            shared=repo/'proof-pipeline';(shared/'source-refs.json').write_text(json.dumps(refs))
            review={'decision':'APPROVED_REVIEWED_SOURCE_ONLY','security_review':'APPROVED','source_refs':refs,'public_safe':True}
            raw=(json.dumps(review,indent=2)+'\n').replace('\n','\r\n').encode();(shared/'source-review.json').write_bytes(raw)
            git('add','.');git('commit','-m','synthetic combined reviewed workflow');head=git('rev-parse','HEAD');actual= subprocess.check_output(['git','-C',str(repo),'show',head+':proof-pipeline/source-review.json']);self.assertEqual(actual,raw)
            (shared/'untracked-secret-test.txt').write_text('never copy this')
            env=dict(os.environ,PYTHONOPTIMIZE='1',PYTHONDONTWRITEBYTECODE='1');digest=sha(raw);wrong=sha(raw.strip());self.assertNotEqual(digest,wrong)
            payloads={}
            for provider in ('azure','aws'):
                builder=shared/provider/'make_payload.py';out=d/(provider+'.tar.gz');snippet='''import importlib.util,pathlib,sys
spec=importlib.util.spec_from_file_location('builder',sys.argv[1]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
print(m.build(pathlib.Path(sys.argv[2]),pathlib.Path(sys.argv[3]),sys.argv[4],public_safe=True,approved_product_commit=sys.argv[5],review_sha=sys.argv[6]))'''
                res=call(sys.executable,'-c',snippet,str(builder),str(repo),str(out),head,source,digest,env=env);self.assertEqual(res.stdout.strip(),sha(out.read_bytes()))
                bad=call(sys.executable,'-c',snippet,str(builder),str(repo),str(d/(provider+'-bad.tar.gz')),head,source,wrong,env=env,check=False);self.assertNotEqual(bad.returncode,0);self.assertFalse((d/(provider+'-bad.tar.gz')).exists())
                with tarfile.open(out) as t:
                    names=t.getnames();self.assertNotIn('untracked-secret-test.txt',names);entry=t.extractfile('run-guest-proof.sh').read();self.assertIn(('RAG_CLOUD_PROVIDER='+provider).encode(),entry);self.assertEqual(entry,(shared/provider/'run-guest-proof.sh').read_bytes());payloads[provider]={n:t.extractfile(n).read() for n in names if n not in ('private-source.bundle','source-manifest.json','run-guest-proof.sh')};unpacked=d/(provider+'-unpacked');t.extractall(unpacked,filter='data')
                dest=d/(provider+'-restored');call(sys.executable,str(unpacked/'restore_from_generated_bundle.py'),'--bundle',str(unpacked),'--out',str(dest),env=env)
                for kind in ('product','proof','harness'):
                    self.assertEqual(call('git','-C',str(dest/kind),'rev-parse','HEAD').stdout.strip(),source)
            self.assertEqual(payloads['azure'],payloads['aws'],'Common code bytes differ across providers')
if __name__=='__main__':unittest.main()
