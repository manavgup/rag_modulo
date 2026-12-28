import base64,datetime as dt,hashlib,json,pathlib,subprocess,tarfile,tempfile,unittest
import validate_plan as vp
import make_payload as mp
import collect_evidence as ce
from test_candidate import scope_config,config

class TestPlan(unittest.TestCase):
 def plan(self):
  c=scope_config();c['image_version']='24.04.01';raw=b'cloud-config';sha=hashlib.sha256(raw).hexdigest()
  v={k:{} for k in vp.WANTED}
  v['azurerm_linux_virtual_machine.runner']={'resource_group_name':vp.TARGET,'location':vp.REGION,'name':vp.TARGET,'size':'Standard_D16as_v5','disable_password_authentication':True,'secure_boot_enabled':True,'vtpm_enabled':True,'identity':[{'type':'UserAssigned','identity_ids':[f"/subscriptions/{c['subscription']}/resourceGroups/{vp.GUARD}/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{vp.GUEST}"]}],'custom_data':base64.b64encode(raw).decode(),'os_disk':[{'disk_size_gb':150,'storage_account_type':'StandardSSD_LRS','name':vp.TARGET+'-os'}],'source_image_reference':[{'publisher':'Canonical','offer':'ubuntu-24_04-lts','sku':'server','version':c['image_version']}],'tags':{'run_id':'code647','expires_at':c['expires_at']}}
  v['azurerm_network_security_group.runner']={'security_rule':[{'name':'deny-all-other-inbound','priority':4096,'direction':'Inbound','access':'Deny','protocol':'*','source_port_range':'*','destination_port_range':'*','source_address_prefix':'*','destination_address_prefix':'*'}]}
  v['azurerm_dev_test_global_vm_shutdown_schedule.runner']={'enabled':True,'timezone':'UTC'}
  p={'applyable':True,'errored':False,'resource_changes':[{'address':k,'mode':'managed','type':vp.WANTED[k],'change':{'actions':['create'],'before':None,'after':a}} for k,a in v.items()]}
  return p,c,sha,v
 def test_exact(self):
  p,c,sha,v=self.plan();self.assertEqual(len(vp.validate(p,c,sha)),8)
 def test_plan_drift(self):
  for addr,key,val in [('azurerm_linux_virtual_machine.runner','identity',[{'type':'SystemAssigned'}]),('azurerm_linux_virtual_machine.runner','custom_data',base64.b64encode(b'bad').decode()),('azurerm_network_security_group.runner','security_rule',[{'access':'Allow'}]),('azurerm_dev_test_global_vm_shutdown_schedule.runner','enabled',False)]:
   p,c,sha,v=self.plan();v[addr][key]=val
   with self.subTest(key=key),self.assertRaises(ValueError):vp.validate(p,c,sha)
 def test_extra_compute_rejected(self):
  p,c,sha,v=self.plan();p['resource_changes'].append({'address':'azurerm_linux_virtual_machine.extra','mode':'managed','type':'azurerm_linux_virtual_machine','change':{'actions':['create']}})
  with self.assertRaises(ValueError):vp.validate(p,c,sha)

class TestEvidence(unittest.TestCase):
 def test_failure_evidence_not_fake_success(self):
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);r=ce.collect(config(),root,1);self.assertEqual(r['result'],'FAIL')
   with tarfile.open(root/'evidence.sanitized.tar.gz') as t:self.assertEqual(t.getnames(),['guest-exit.json'])
 def test_missing_pass_proof_rejected(self):
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);self.assertEqual(ce.collect(config(),root,0)['result'],'FAIL')
   with tarfile.open(root/'evidence.sanitized.tar.gz') as t:self.assertEqual(json.load(t.extractfile('guest-exit.json'))['evidence_validation'],'FAILED')
 def test_tokens_refused(self):
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);e=root/'runtime/evidence';e.mkdir(parents=True);(e/'browser-results.json').write_text('{"access_token":"secret"}')
   with self.assertRaises(ValueError):ce.collect(config(),root,1)

class TestPayload(unittest.TestCase):
 def test_generated_from_commit_not_untracked(self):
  with tempfile.TemporaryDirectory() as d:
   repo=pathlib.Path(d)/'repo';repo.mkdir()
   def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,text=True).strip()
   git('init');git('config','user.email','test@example.invalid');git('config','user.name','test')
   (repo/'seed').write_text('fixture');git('add','seed');git('commit','-m','seed');base=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}')
   refs={}
   for name in ('product','proof','harness'):
    ref='private-artifact-'+name;git('update-ref','refs/remotes/origin/'+ref,base);refs[name]={'ref':ref,'commit':base,'tree':tree}
   for f in mp.FILES:
    path=repo/'proof-pipeline'/('azure/run-guest-proof.sh' if f=='run-guest-proof.sh' else f);path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fixture')
   (repo/'proof-pipeline/source-refs.json').write_text(json.dumps(refs));git('add','.');git('commit','-m','reviewed code');head=git('rev-parse','HEAD')
   (repo/'proof-pipeline/private-token').write_text('untracked secret')
   out=pathlib.Path(d)/'payload.tar.gz';mp.build(repo,out,head)
   with tarfile.open(out) as t:
    self.assertEqual(set(t.getnames()),mp.FILES|{'private-source.bundle','source-manifest.json'})
   git('update-ref','refs/remotes/origin/private-artifact-product',head)
   with self.assertRaises(ValueError):mp.build(repo,pathlib.Path(d)/'bad.tar.gz',head)
 def test_public_mode_requires_review_and_all_commits_merged(self):
  with tempfile.TemporaryDirectory() as d:
   repo=pathlib.Path(d)/'repo';repo.mkdir()
   def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,text=True).strip()
   git('init');git('config','user.email','test@example.invalid');git('config','user.name','test')
   (repo/'seed').write_text('safe-main');git('add','seed');git('commit','-m','main');base=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}');git('update-ref','refs/remotes/origin/main',base)
   refs={name:{'ref':'private-artifact-'+name,'commit':base,'tree':tree} for name in ('product','proof','harness')}
   for f in mp.FILES:
    path=repo/'proof-pipeline'/('azure/run-guest-proof.sh' if f=='run-guest-proof.sh' else f);path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fixture')
   folder=repo/'proof-pipeline';(folder/'source-refs.json').write_text(json.dumps(refs))
   reviewed={'decision':'APPROVED_REVIEWED_SOURCE_ONLY','security_review':'APPROVED','source_refs':refs,'public_safe':True}
   raw=json.dumps(reviewed).encode();(folder/'source-review.json').write_bytes(raw);h=hashlib.sha256(raw).hexdigest()
   git('add','.');git('commit','-m','reviewed orchestration');head=git('rev-parse','HEAD')
   mp.build(repo,pathlib.Path(d)/'public-safe.tar.gz',head,public_safe=True,approved_product_commit=base,review_sha=h)
   with self.assertRaises(ValueError):mp.build(repo,pathlib.Path(d)/'no-review.tar.gz',head,public_safe=True,approved_product_commit=base)
   with self.assertRaises(ValueError):mp.build(repo,pathlib.Path(d)/'wrong-review.tar.gz',head,public_safe=True,approved_product_commit=base,review_sha='0'*64)
   # Private/unmerged candidate must never enter public payload even with a forged-looking new review.
   refs['product'].update(commit=head,tree=git('rev-parse',head+'^{tree}'));(folder/'source-refs.json').write_text(json.dumps(refs));reviewed['source_refs']=refs;raw=json.dumps(reviewed).encode();(folder/'source-review.json').write_bytes(raw);git('add','.');git('commit','-m','unmerged source attempt');new=git('rev-parse','HEAD')
   with self.assertRaises(subprocess.CalledProcessError):mp.build(repo,pathlib.Path(d)/'not-merged.tar.gz',new,public_safe=True,approved_product_commit=head,review_sha=hashlib.sha256(raw).hexdigest())
if __name__=='__main__':unittest.main()
