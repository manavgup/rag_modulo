import copy,datetime as dt,hashlib,io,json,pathlib,tarfile,tempfile,unittest
from urllib.parse import urlsplit,parse_qs
import guest_transport as g
import scope_contract as s
import render_cloud_init as render
import make_terraform as tf

NOW=dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
STAMP=lambda t:t.strftime('%Y-%m-%dT%H:%M:%SZ')
SUB='12345678-1234-4234-9234-123456789abc'
GUEST='87654321-1234-4234-9234-123456789abc'
ACCOUNT='ragproof0123456789abcd'
class Reply(io.BytesIO):
    status=201

def config(data=b'payload'):
 return {'account':ACCOUNT,'client_id':GUEST,'payload_sha256':hashlib.sha256(data).hexdigest(),'source_commit':'a'*40,'lease_end':STAMP(NOW+dt.timedelta(hours=3)),'work_deadline':STAMP(NOW+dt.timedelta(hours=2,minutes=30))}

def scope_config():
 return {'repository_private':True,'source_classification':'PRIVATE_REVIEWED_SOURCE','approved_product_commit':'a'*40,'security_review_sha256':'c'*64,'repository':'example-owner/private-647','repository_id':'1234','owner_id':'42123456','public_source_repository':'example-owner/public-source','ref':'refs/heads/proof/code-only-azure-647','environment':'rag-cloud-codeonly-azure-647','source_commit':'a'*40,'payload_sha256':'b'*64,'subscription':SUB,'guest_client_id':GUEST,'vm_size':'Standard_D16as_v5','disk_gib':150,'region':s.REGION,'target':s.TARGET,'guard':s.GUARD,'guest_identity_name':s.GUEST,'app_ingress':[],'ssh_ingress':[],'static_cloud_credentials':False,'expires_at':STAMP(NOW+dt.timedelta(hours=3)),'work_deadline':STAMP(NOW+dt.timedelta(hours=2,minutes=30)),'fresh_price_evidence_usd':3.0,'ceiling_usd':5.0,'pricing_checked_at':STAMP(NOW)}

class TestCandidate(unittest.TestCase):
 def test_exact_private_scope(self):
  c=scope_config(); self.assertEqual(len(s.scope(c,NOW)),64)
  for key,value in [('repository_private',False),('repository','example-owner/public-source'),('app_ingress',[443]),('ssh_ingress',[22]),('static_cloud_credentials',True),('vm_size','Standard_D48as_v5'),('disk_gib',300),('ceiling_usd',6.0),('expires_at',STAMP(NOW+dt.timedelta(hours=4)))]:
   with self.subTest(key=key),self.assertRaises(ValueError):s.scope({**c,key:value},NOW)
 def test_grant_exact(self):
  x=s.grants(SUB,ACCOUNT);self.assertEqual(x['guest_payload']['data_actions'],[s.READ]);self.assertEqual(x['guest_evidence']['data_actions'],[s.WRITE]);self.assertEqual(x['deploy_assign']['actions'],[s.IDENTITY_READ,s.ASSIGN]);self.assertTrue(all('/ragproof-state' not in y['scope'] for y in x.values()));self.assertNotIn('roleAssignments',json.dumps(x));self.assertNotIn('runCommand',json.dumps(x))
 def test_owner_plan(self):
  data=b'plan';h=hashlib.sha256(data).hexdigest();scope='b'*64;approval={'plan_sha256':h,'scope_sha256':scope,'decision':'OWNER_APPROVED_EXACT_PLAN'}
  s.verify_approval(data,h,scope,approval)
  with self.assertRaises(ValueError):s.verify_approval(b'changed',h,scope,approval)
  with self.assertRaises(ValueError):s.verify_approval(data,h,scope,{})
 def test_claim_exact(self):
  c=scope_config();actual={'private':True,'id':1234,'full_name':c['repository'],'owner':{'id':42123456}};sub='repo:example-owner/private-647:environment:rag-cloud-codeonly-azure-647'
  context={'repository':c['repository'],'repository_id':'1234','repository_owner_id':'42123456','ref':c['ref'],'event_name':'push','run_attempt':'1','sha':c['source_commit'],'workflow_sha':c['source_commit'],'environment':c['environment'],'sub':sub,'iss':'https://token.actions.githubusercontent.com','aud':'api://AzureADTokenExchange'}
  s.verify_context(context,c,actual,sub)
  for key,val in [('aud','sts.amazonaws.com'),('ref','refs/heads/main'),('event_name','pull_request'),('run_attempt','2'),('repository_id','999')]:
   with self.assertRaises(ValueError):s.verify_context({**context,key:val},c,actual,sub)
  with self.assertRaises(ValueError):s.verify_context(context,c,{**actual,'private':False},sub)
 def test_guest_time(self):
  c=config();g.validate(c,NOW)
  for key,val in [('account','evil.example'),('source_commit','main'),('client_id','bad'),('work_deadline',STAMP(NOW+dt.timedelta(hours=4))),('lease_end',STAMP(NOW+dt.timedelta(hours=4)))]:
   with self.assertRaises(g.GateError):g.validate({**c,key:val},NOW)
 def test_fetch_uses_imds_and_exact_aad_blob(self):
  c=config();calls=[]
  def request(req,timeout):
   calls.append(req);return Reply(json.dumps({'access_token':'t'*48,'token_type':'Bearer'}).encode() if len(calls)==1 else b'payload')
  with tempfile.TemporaryDirectory() as d:
   f=pathlib.Path(d)/'payload';g.fetch(c,f,request);self.assertEqual(f.read_bytes(),b'payload')
  self.assertEqual(urlsplit(calls[0].full_url).hostname,'169.254.169.254');self.assertEqual(parse_qs(urlsplit(calls[0].full_url).query)['client_id'],[GUEST]);self.assertEqual(calls[0].headers['Metadata'],'true');self.assertIn('/ragproof-payload/payload-',calls[1].full_url);self.assertEqual(calls[1].headers['Authorization'],'Bearer '+'t'*48)
 def test_invalid_payload(self):
  calls=[]
  def request(req,timeout):
   calls.append(req);return Reply(json.dumps({'access_token':'t'*48,'token_type':'Bearer'}).encode() if len(calls)==1 else b'changed')
  with tempfile.TemporaryDirectory() as d,self.assertRaises(g.GateError):g.fetch(config(),pathlib.Path(d)/'payload',request)
 def test_archive_escape_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);archive=root/'bad.tar.gz'
   with tarfile.open(archive,'w:gz') as t:
    m=tarfile.TarInfo('../escape');m.size=1;t.addfile(m,io.BytesIO(b'x'))
   with self.assertRaises(g.GateError):g.unpack(archive,root/'unpacked')
   self.assertFalse((root/'unpacked').exists())
 def test_guest_evidence_no_overwrite_or_state(self):
  c=config();calls=[]
  def request(req,timeout):
   calls.append(req);return Reply(json.dumps({'access_token':'t'*48,'token_type':'Bearer'}).encode())
  name=f"evidence-{c['source_commit']}-{c['payload_sha256']}.tar.gz";g.put(c,name,b'evidence',request)
  self.assertEqual(calls[-1].get_method(),'PUT');self.assertIn('/ragproof-evidence/',calls[-1].full_url);self.assertEqual(calls[-1].headers['If-none-match'],'*')
  with self.assertRaises(g.GateError):g.put(c,'state.tfstate',b'x',request)
 def test_cloud_init_no_private_source(self):
  script=(pathlib.Path(__file__).parent/'guest_transport.py').read_text(); raw=render.data(config(),script);self.assertLess(len(raw),65536);self.assertTrue(raw.startswith(b'#cloud-config\n'));self.assertNotIn(b'PRIVATE KEY',raw);self.assertNotIn(b'SAS_TOKEN',raw);self.assertIn(b'--no-block',raw);self.assertIn(b'runuser -u ragrunner',raw)
 def test_terraform_adapter(self):
  base=pathlib.Path(__file__).parent/'terraform-base'
  with tempfile.TemporaryDirectory() as d:
   dest=pathlib.Path(d)/'root';tf.adapt(base,dest);main=(dest/'main.tf').read_text();self.assertNotIn('ssh-from-operator-only',main);self.assertIn('deny-all-other-inbound',main);self.assertIn('identity_ids = [var.guest_identity_id]',main);self.assertIn('custom_data = var.bootstrap_cloud_init_b64',main);self.assertEqual((dest/'backend.tf').read_text(),'terraform {\n  backend "azurerm" {}\n}\n')
if __name__=='__main__':unittest.main()
