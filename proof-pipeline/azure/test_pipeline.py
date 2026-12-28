"""Offline actual wrapper gates with synthetic config/fake GitHub and Azure APIs. No network."""
import base64,copy,datetime as dt,json,os,pathlib,subprocess,tempfile,unittest
import pipeline as p
import owner_bootstrap_plan as ob
import owner_bootstrap as owner
from test_candidate import scope_config,SUB,GUEST,ACCOUNT,NOW,STAMP


def cfg(public=True):
    c=scope_config();c.pop('payload_sha256');c.update(repository_private=not public,repository='example-owner/public-source' if public else 'example-owner/private-647',source_classification='PUBLIC_REVIEWED_SOURCE' if public else 'PRIVATE_REVIEWED_SOURCE',security_review_sha256='b'*64,owner_no_admin_bypass_verified=True,tenant_id='22345678-1234-4234-9234-123456789abc',deploy_client_id='32345678-1234-4234-9234-123456789abc',deploy_principal_id='42345678-1234-4234-9234-123456789abc',guest_principal_id='52345678-1234-4234-9234-123456789abc',cleanup_principal_id='62345678-1234-4234-9234-123456789abc',controller_job_id='72345678-1234-4234-9234-123456789abc',storage_account=ACCOUNT,image_version='24.04.01',cleanup_at=STAMP(NOW+dt.timedelta(hours=2,minutes=40)),quota_checked_at=STAMP(NOW),available_vcpus=16,sku_restrictions=[],owner_role_receipt_sha256='c'*64,subscription_inventory_before_sha256='d'*64,evidence_reader_principal_id=None,evidence_reader_principal_type=None)
    c['measured_subject']=f"repo:{c['repository']}:environment:{c['environment']}";return c

def env(c):return {'PROOF_CONFIG_JSON':json.dumps(c),'PROOF_CONFIG_SHA256':p.sha(p.canonical(c)),'PROOF_EXPECTED_SHA':c['source_commit']}
def context(c):return {'repository':c['repository'],'repository_id':c['repository_id'],'repository_owner_id':c['owner_id'],'ref':c['ref'],'event_name':'push','run_attempt':'1','sha':c['source_commit'],'workflow_sha':c['source_commit'],'environment':c['environment'],'sub':c['measured_subject'],'iss':'https://token.actions.githubusercontent.com','aud':'api://AzureADTokenExchange','ref_type':'branch','workflow_ref':c['repository']+'/'+p.WORKFLOW+'@'+c['ref'],'run_id':'12345'}
def github_env(c):return {**env(c),'GITHUB_REPOSITORY':c['repository'],'GITHUB_REPOSITORY_ID':c['repository_id'],'GITHUB_REPOSITORY_OWNER_ID':c['owner_id'],'GITHUB_REF':c['ref'],'GITHUB_REF_TYPE':'branch','GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','GITHUB_SHA':c['source_commit'],'GITHUB_WORKFLOW_SHA':c['source_commit'],'GITHUB_WORKFLOW_REF':c['repository']+'/'+p.WORKFLOW+'@'+c['ref'],'GITHUB_RUN_ID':'12345','GH_TOKEN':'synthetic','ACTIONS_ID_TOKEN_REQUEST_URL':'https://test.actions.githubusercontent.com/token','ACTIONS_ID_TOKEN_REQUEST_TOKEN':'synthetic'}
class FakeGitHub:
    def __init__(self,c):
        self.c=c;self.claims=context(c);self.calls=[];self.repo={'private':c['repository_private'],'id':int(c['repository_id']),'owner':{'id':int(c['owner_id'])},'full_name':c['repository']}
        self.environment={'protection_rules':[{'type':'required_reviewers','reviewers':[{'type':'User','reviewer':{'id':int(c['owner_id'])}}]}],'deployment_branch_policy':{'protected_branches':False,'custom_branch_policies':True},'can_admins_bypass':False}
        self.policies={'total_count':1,'branch_policies':[{'name':'proof/code-only-azure-647','type':'branch'}]}
    def __call__(self,url,key):
        self.calls.append(url)
        if 'deployment-branch-policies' in url:return self.policies
        if '/environments/' in url:return self.environment
        if url.startswith('https://api.github.com/repos/'):return self.repo
        payload=base64.urlsafe_b64encode(json.dumps(self.claims).encode()).decode().rstrip('=');return {'value':'head.'+payload+'.signature'}

class FakeAzure:
    def __init__(self,c):self.c=c;self.drift=False;self.calls=[]
    def azj(self,*args):
        x=' '.join(args);self.calls.append(x);c=self.c
        if x=='account show':return {'id':c['subscription'],'tenantId':c['tenant_id'],'state':'Enabled','user':{'type':'servicePrincipal','name':c['deploy_client_id']}}
        if x.startswith('group show'):return {'id':p.scope(c),'location':c['region']}
        if x.startswith('resource list'):return []
        if x.startswith('storage account show'):return {'id':p.storage(c),'allowBlobPublicAccess':False,'allowSharedKeyAccess':False,'minimumTlsVersion':'TLS1_2','enableHttpsTrafficOnly':True,'encryption':{'services':{'blob':{'enabled':True}}},'provisioningState':'Succeeded'}
        if '/blobServices/default/containers/' in x:
            u=args[-1].split('?')[0].split('https://management.azure.com')[-1];return {'id':u,'properties':{'publicAccess':'None'}}
        if '/jobSchedules?' in x:return {'value':[{'properties':{'schedule':{'name':n},'runbook':{'name':'expiry-cleanup'}}} for n in ('expiry-primary','expiry-retry')]}
        if '/schedules/' in x:
            name=x.split('/schedules/')[-1].split('?')[0];when=p.schedules(c)[name].isoformat();return {'properties':{'isEnabled':not self.drift,'frequency':'OneTime','startTime':when,'nextRun':when}}
        if '/runbooks/' in x:return {'properties':{'state':'Published'}}
        if '/jobs/' in x:return {'properties':{'status':'Completed','runbook':{'name':'expiry-preflight'}}}
        if '/automationAccounts/' in x:return {'identity':{'principalId':c['cleanup_principal_id'],'type':'SystemAssigned'}}
        raise AssertionError(x)
    def az(self,*args):
        x=' '.join(args);c=self.c
        if '/runbooks/expiry-preflight/content' in x:return p.runbook(c,'preflight')
        if '/runbooks/expiry-cleanup/content' in x:return p.runbook(c,'cleanup')
        if '/output?' in x:return json.dumps({'result':'EMPTY_GROUP_READ_ONLY_VERIFIED','target':c['target'],'cleanup_at':c['cleanup_at'],'expires_at':c['expires_at'],'resource_count':0})
        raise AssertionError(x)

class TestPipeline(unittest.TestCase):
    def test_default_no_cloud(self):
        with self.assertRaises(ValueError):p.config({})
        with self.assertRaises(ValueError):p.config(env(json.loads((p.ROOT/'config.example.json').read_text())))
    def test_public_resolved_gate(self):
        c=cfg();self.assertEqual(p.config(env(c)),c)
        for k,v in [('source_classification','UNRESOLVED'),('security_review_sha256',''),('owner_no_admin_bypass_verified',False),('repository_private',True),('approved_product_commit','main')]:
            with self.subTest(k=k),self.assertRaises(ValueError):p.config(env({**c,k:v}))
    def test_real_env_policy_before_token(self):
        c=cfg();fake=FakeGitHub(c);p.verify_context(c,github_env(c),fake);self.assertEqual(len(fake.calls),4)
        fake=FakeGitHub(c);fake.environment['protection_rules']=[]
        with self.assertRaises(ValueError):p.verify_context(c,github_env(c),fake)
        self.assertFalse(any('actions.githubusercontent.com' in x for x in fake.calls))
    def test_wrong_branch_policy_or_admin_bypass(self):
        c=cfg()
        for kind in ('branch','bypass'):
            fake=FakeGitHub(c)
            if kind=='branch':fake.policies['branch_policies'][0]['name']='*'
            else:fake.environment['can_admins_bypass']=True
            with self.assertRaises(ValueError):p.verify_context(c,github_env(c),fake)
    def test_real_claim_mutation(self):
        c=cfg();fake=FakeGitHub(c);fake.claims['sub']='repo:example-owner/public-source:environment:*'
        with self.assertRaises(ValueError):p.verify_context(c,github_env(c),fake)
    def test_azure_actual_controller_readback(self):
        c=cfg();r=FakeAzure(c);p.prereq(r,c,apply=True)
        r.drift=True
        with self.assertRaises(ValueError):p.prereq(r,c,apply=True)
        self.assertFalse(any(' --method put' in x for x in r.calls))
    def test_approval_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            f=pathlib.Path(d)/'plan';f.write_bytes(b'saved');h=p.sha(b'saved');m={'plan_sha256':h,'scope_sha256':'a'*64};e={'OWNER_APPROVED_PLAN_SHA256':h,'PLANNED_SHA256':h,'OWNER_APPROVED_SCOPE_SHA256':'a'*64,'PLANNED_SCOPE_SHA256':'a'*64};p.approval(cfg(),m,f,e)
            for k in e:
                with self.assertRaises(ValueError):p.approval(cfg(),m,f,{**e,k:'0'*64})
            f.write_bytes(b'changed')
            with self.assertRaises(ValueError):p.approval(cfg(),m,f,e)
    def test_no_public_artifact_or_static_credentials(self):
        workflow=(p.ROOT.parent.parent/'.github/workflows/azure-codeonly-proof.yml').read_text()
        self.assertNotIn('upload-artifact',workflow);self.assertNotIn('client-secret:',workflow);self.assertIn('actions: read',workflow);self.assertIn('always()',workflow);self.assertIn('OWNER_APPROVED_SCOPE_SHA256',workflow)
    def test_optional_evidence_reader_scope(self):
        c=cfg();m=ob.model(c);self.assertNotIn('optional_evidence_reader',m['entries']);cid='82345678-1234-4234-9234-123456789abc';c.update(evidence_reader_principal_id=cid,evidence_reader_principal_type='User');m=ob.model(c)
        r=m['entries']['optional_evidence_reader'];self.assertEqual(r['data_actions'],['Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read']);self.assertTrue(r['scope'].endswith('/ragproof-evidence'));self.assertNotIn('write',json.dumps(r));self.assertEqual(r['principal'],'OPTIONAL_EVIDENCE_READER')
    def test_owner_execute_missing_approval_no_calls(self):
        class NoneAllowed:
            def __getattr__(self,k):raise AssertionError('unexpected Azure call')
        with tempfile.TemporaryDirectory() as d,self.assertRaises(ValueError):owner.setup(NoneAllowed(),cfg(),pathlib.Path(d),'')
if __name__=='__main__':unittest.main()
