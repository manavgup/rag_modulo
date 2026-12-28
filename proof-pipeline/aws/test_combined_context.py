"""Real combined repo filesystem/Git integration; no GH or AWS access."""
import base64,datetime as dt,hashlib,json,os,pathlib,re,shutil,subprocess,sys,tarfile,tempfile,unittest
from make_payload import FILES
HERE=pathlib.Path(__file__).resolve().parent
PROVIDER={'pipeline.py','make_payload.py','render_cloud_init.py','verify_plan.py','policy_generator.py','guest_transport.py','run-guest-proof.sh'}
class CombinedLayoutTests(unittest.TestCase):
    def test_real_combined_layout_context_payload_restore(self):
        with tempfile.TemporaryDirectory() as td:
            folder=pathlib.Path(td);repo=folder/'repo';repo.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,text=True).strip()
            git('init');git('config','user.email','fixture@example.invalid');git('config','user.name','fixture');git('config','core.autocrlf','false')
            (repo/'seed').write_text('synthetic source without private code\n');git('add','seed');git('commit','-m','merged seed')
            seed=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}');git('update-ref','refs/remotes/origin/main',seed)
            common=repo/'proof-pipeline';aws=common/'aws';aws.mkdir(parents=True)
            # Match actual installation: parent-only shared restore/evidence,
            # provider-only worker/pipeline. A standalone sibling copy must not mask imports.
            for f in PROVIDER:shutil.copyfile(HERE/f,aws/f)
            for f in FILES-{'run-guest-proof.sh'}:
                dest=common/f;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(HERE.parent/f,dest)
            self.assertFalse((aws/'collect_evidence.py').exists())
            self.assertFalse((aws/'restore_from_generated_bundle.py').exists())
            refmap={name:{'ref':'private-artifact-'+name,'commit':seed,'tree':tree} for name in ('product','proof','harness')}
            (common/'source-refs.json').write_text(json.dumps(refmap)+'\n')
            review={'decision':'APPROVED_REVIEWED_SOURCE_ONLY','security_review':'APPROVED','source_refs':refmap,'public_safe':True}
            raw=(json.dumps(review,indent=2)+'\n').replace('\n','\r\n').encode()
            (common/'source-review.json').write_bytes(raw)
            git('add','.');git('commit','-m','reviewed exact combined proof source');head=git('rev-parse','HEAD')
            self.assertEqual(subprocess.check_output(['git','-C',str(repo),'show',head+':proof-pipeline/source-review.json']),raw)
            clock=dt.datetime.now(dt.timezone.utc)
            c={'repository':'manavgup/rag_modulo','repository_id':'796125713','owner_id':'22166641','repository_visibility':'public',
               'ref':'refs/heads/proof/code-only-aws-647','environment':'rag-cloud-codeonly-aws-647','source_commit':head,'account':'123456789012',
               'ami':'ami-0123456789abcdef0','snapshot':'snap-0123456789abcdef0','expires_at':(clock+dt.timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ'),
               'price_estimate_usd':3.5,'price_checked_at':(clock-dt.timedelta(seconds=5)).isoformat(),'budget_ceiling_usd':5,
               'subject':'repo:manavgup/rag_modulo:environment:rag-cloud-codeonly-aws-647','controller_code_sha256':base64.b64encode(b'c'*32).decode(),
               'region':'ca-central-1','vm_type':'m6a.4xlarge','disk_gib':150,'environment_id':12345,'admins_bypass_disabled':True,'source_review_sha256':hashlib.sha256(raw).hexdigest()}
            canonical=lambda obj:json.dumps(obj,sort_keys=True,separators=(',',':')).encode()
            parent_env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')}
            env=parent_env|{'AWS_SCOPE_JSON':json.dumps(c),'AWS_APPROVED_SCOPE_SHA256':hashlib.sha256(canonical(c)).hexdigest(),
               'GITHUB_REPOSITORY':c['repository'],'GITHUB_REPOSITORY_ID':c['repository_id'],'GITHUB_REPOSITORY_OWNER_ID':c['owner_id'],'GITHUB_REF':c['ref'],
               'GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','GITHUB_SHA':head,'GITHUB_WORKFLOW_SHA':head,'GITHUB_WORKFLOW_REF':c['repository']+'/.github/workflows/aws-codeonly-proof.yml@'+c['ref'],
               'GITHUB_RUN_ID':'1234','GH_TOKEN':'synthetic-no-network','ACTIONS_ID_TOKEN_REQUEST_URL':'https://fixture.actions.githubusercontent.com/oidc','ACTIONS_ID_TOKEN_REQUEST_TOKEN':'synthetic-no-network',
               'GITHUB_WORKSPACE':str(repo),'PYTHONDONTWRITEBYTECODE':'1','PYTHONOPTIMIZE':'1'}
            # Fresh interpreter from unrelated cwd: none of candidate test imports are inherited.
            # Patch both network entrypoints before exercising real code.
            child=r"""
import sys,os,pathlib,base64,json,hashlib
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(os.environ['GITHUB_WORKSPACE'])/'proof-pipeline/aws'))
import pipeline
c=pipeline.config();env=os.environ
root=pathlib.Path(env['GITHUB_WORKSPACE']);common=root/'proof-pipeline'
if pipeline.SHARED!=common or pathlib.Path(pipeline._evidence.__file__).parent!=common:raise RuntimeError('Wrong shared module')
api='https://api.github.com/repos/'+c['repository']
protect=api+'/environments/'+c['environment']
claim={'iss':'https://token.actions.githubusercontent.com','aud':'sts.amazonaws.com','sub':c['subject'],'repository':c['repository'],'repository_id':c['repository_id'],'repository_owner_id':c['owner_id'],'repository_visibility':c['repository_visibility'],'environment':c['environment'],'ref':c['ref'],'sha':c['source_commit'],'workflow_sha':c['source_commit'],'workflow_ref':env['GITHUB_WORKFLOW_REF'],'event_name':'push','run_attempt':'1','run_id':env['GITHUB_RUN_ID']}
def fake(url,token):
    if token!='synthetic-no-network':raise RuntimeError('Unexpected token')
    if url==api:return {'private':False,'visibility':'public','id':int(c['repository_id']),'owner':{'id':int(c['owner_id'])},'full_name':c['repository']}
    if url==protect:return {'id':c['environment_id'],'deployment_branch_policy':{'protected_branches':False,'custom_branch_policies':True},'can_admins_bypass':False,'protection_rules':[{'type':'required_reviewers','reviewers':[{'type':'User','reviewer':{'id':int(c['owner_id'])}}]}]}
    if url==protect+'/deployment-branch-policies?per_page=100':return {'total_count':1,'branch_policies':[{'name':c['ref'].removeprefix('refs/heads/'),'type':'branch'}]}
    if url=='https://fixture.actions.githubusercontent.com/oidc?audience=sts.amazonaws.com':return {'value':'fake.'+base64.urlsafe_b64encode(json.dumps(claim).encode()).decode().rstrip('=')+'.fake'}
    raise RuntimeError('Unexpected mocked HTTP target')
with patch.object(pipeline,'https',side_effect=fake),patch.object(pipeline,'aws',side_effect=RuntimeError('AWS forbidden in offline test')),patch('urllib.request.build_opener',side_effect=RuntimeError('Real HTTP forbidden')):
    unchanged=pipeline.canonical(c)
    pipeline.context(c,claims=True)
    if pipeline.canonical(c)!=unchanged or pipeline.sha(unchanged)!=env['AWS_APPROVED_SCOPE_SHA256']:raise RuntimeError('Approved scope changed')
    manifest=json.loads((common/'source-refs.json').read_text())
    out=root.parent/'payload.tar.gz'
    digest=pipeline.build(root,out,c['source_commit'],public_safe=True,approved_product_commit=manifest['product']['commit'],review_sha=c['source_review_sha256'])
    if digest!=hashlib.sha256(out.read_bytes()).hexdigest():raise RuntimeError('Payload digest mismatch')
    bad=dict(c);bad['source_review_sha256']=hashlib.sha256((common/'source-review.json').read_bytes().strip()).hexdigest()
    if bad['source_review_sha256']==c['source_review_sha256']:raise RuntimeError('Fixture missing line ending')
    try:pipeline.context(bad,claims=True)
    except ValueError:pass
    else:raise RuntimeError('Trimmed receipt digest accepted')
print('Combined checkout: exact raw review/owner scope, protected claims and shared evidence import passed.')
"""
            # PYTHONOPTIMIZE=1 demonstrates explicit gate checks are not bypassed.
            run=subprocess.run([sys.executable,'-B','-c',child],cwd=folder,env=env,capture_output=True,text=True,timeout=45)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            self.assertIn('Combined checkout:',run.stdout)
            extracted=folder/'source';extracted.mkdir()
            with tarfile.open(folder/'payload.tar.gz') as tar:
                self.assertEqual(set(tar.getnames()),FILES|{'private-source.bundle','source-manifest.json'})
                for name in ('restore_from_generated_bundle.py','collect_evidence.py','run-guest-proof.sh'):
                    expected=aws/name if name=='run-guest-proof.sh' else common/name
                    self.assertEqual(tar.extractfile(name).read(),expected.read_bytes())
                tar.extractall(extracted,filter='data')
            restored=folder/'restored'
            run=subprocess.run([sys.executable,'-B',str(extracted/'restore_from_generated_bundle.py'),'--bundle',str(extracted),'--out',str(restored)],cwd=folder,env=env,capture_output=True,text=True,timeout=45)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)
            for n in ('product','proof','harness'):
                self.assertEqual(subprocess.check_output(['git','-C',str(restored/n),'rev-parse','HEAD'],text=True).strip(),seed)
            manifest=json.loads((extracted/'source-manifest.json').read_text());manifest['bundle_sha256']='0'*64
            (extracted/'source-manifest.json').write_text(json.dumps(manifest))
            run=subprocess.run([sys.executable,'-B',str(extracted/'restore_from_generated_bundle.py'),'--bundle',str(extracted),'--out',str(folder/'bad-restored')],cwd=folder,env=env,capture_output=True,text=True,timeout=45)
            self.assertNotEqual(run.returncode,0)
            self.assertFalse((folder/'bad-restored').exists())
    def test_unconfigured_workflow_blocks_before_checkout_or_aws(self):
        text=(HERE.parent.parent/'.github/workflows/aws-codeonly-proof.yml').read_text()
        matches=re.findall(r"          python3 -B - <<'PY_SCOPE'\n(.*?)          PY_SCOPE",text,re.S)
        self.assertEqual(len(matches),2)
        for source in matches:
            block='\n'.join(line.removeprefix('          ') for line in source.splitlines())
            env={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL')}
            env.update(AWS_SCOPE_JSON='',AWS_APPROVED_SCOPE_SHA256='',GITHUB_SHA='a'*40,GITHUB_WORKFLOW_SHA='a'*40)
            run=subprocess.run([sys.executable,'-B','-c',block],env=env,capture_output=True,text=True,timeout=10)
            self.assertNotEqual(run.returncode,0)
            self.assertIn('stop before checkout',run.stderr)
        self.assertIn('permissions: {}',text)
        self.assertNotIn('deployments: write',text)
        self.assertNotIn('actions: write',text)
        self.assertEqual(text.count('actions: read'),2)
if __name__=='__main__':unittest.main()
