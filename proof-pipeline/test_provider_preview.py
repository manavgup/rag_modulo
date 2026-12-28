"""Read-only preview contracts, synthetic stream/checkout only."""
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch
import provider_preview as p

def context(provider):
    ref=f'refs/heads/proof/code-only-{provider}-647';sha='a'*40
    return {'RAG_PREVIEW_EXPECTED_SHA':sha,'GITHUB_REPOSITORY':p.REPO,'GITHUB_REF':ref,'GITHUB_REF_TYPE':'branch','GITHUB_SHA':sha,'GITHUB_WORKFLOW_SHA':sha,'GITHUB_WORKFLOW_REF':p.REPO+'/'+p.WORKFLOW+'@'+ref,'GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','PUSH_CREATED':'false','PUSH_FORCED':'false','PUSH_DELETED':'false'}

def stream(provider):
    wanted=p.AWS_EXPECTED if provider=='aws' else p.AZURE_EXPECTED
    return [{'type':'planned_change','change':{'action':'create','resource':{'addr':addr}}} for addr in sorted(wanted)]+[{'type':'change_summary','changes':{'add':len(wanted),'change':0,'remove':0}}]

def encode(rows):return '\n'.join(json.dumps(x) for x in rows)

class PreviewContract(unittest.TestCase):
    def test_exact_context(self):
        for provider in ('aws','azure'):
            env=context(provider);p.context(provider,env)
            for name,val in {'GITHUB_REF':'refs/heads/main','GITHUB_EVENT_NAME':'pull_request','PUSH_CREATED':'true','PUSH_FORCED':'true','PUSH_DELETED':'true','GITHUB_RUN_ATTEMPT':'2','GITHUB_WORKFLOW_SHA':'b'*40,'RAG_PREVIEW_EXPECTED_SHA':'','RUNNER_DEBUG':'1'}.items():
                with self.subTest(provider=provider,name=name),self.assertRaises(ValueError):p.context(provider,{**env,name:val})
            with self.assertRaises(ValueError):p.context('azure' if provider=='aws' else 'aws',env)
    def test_exact_create_summary(self):
        for provider in ('aws','azure'):
            expected=stream(provider);r=p.summarize(provider,encode(expected));self.assertFalse(r['apply_executed']);self.assertFalse(r['application_acceptance'])
            for bad in [expected[1:],expected+[expected[0]],expected+[{'type':'diagnostic','diagnostic':{'severity':'error'}}],[{**expected[0],'change':{**expected[0]['change'],'action':'delete'}}]+expected[1:],expected[:-1]+[{'type':'change_summary','changes':{'add':len(expected)-1,'change':1,'remove':0}}]]:
                with self.assertRaises(ValueError):p.summarize(provider,encode(bad))
    def test_preview_fixture_uses_same_topology_no_remote_backend(self):
        for provider,env in [('aws',{'AWS_PREVIEW_ACCOUNT_ID':'123456789012','AWS_PREVIEW_AMI_ID':'ami-0123456789abcdef0'}),('azure',{'AZURE_PREVIEW_SUBSCRIPTION_ID':'12345678-1234-1234-1234-123456789abc','AZURE_PREVIEW_IMAGE_VERSION':'24.04.01'})]:
            with tempfile.TemporaryDirectory() as d:
                folder=pathlib.Path(d)
                work=p.prepare(provider,folder,env)
                all_tf='\n'.join(x.read_text() for x in work.glob('*.tf'))
                self.assertNotIn('backend "',all_tf)
                self.assertTrue((work/'.terraform.lock.hcl').exists())
                source=p.ROOT/('aws/terraform' if provider=='aws' else 'azure/terraform-base')/'.terraform.lock.hcl'
                self.assertEqual((work/'.terraform.lock.hcl').read_bytes(),source.read_bytes())
                self.assertIn('user_data_base64' if provider=='aws' else 'custom_data',all_tf)
                self.assertNotIn('data.aws_iam_role.expiry',all_tf)
                self.assertNotIn('ssh-from-operator-only',all_tf)
                self.assertFalse((folder/'inert-key').exists())
                self.assertFalse(any(work.glob('*.tfstate*')))
    def test_actual_preview_command_is_plan_only(self):
        for provider in ('aws','azure'):
            env={**context(provider),'TERRAFORM':'fixture-terraform'}
            seen=[]
            def fake_run(args,**kw):
                seen.append(args)
                return encode(stream(provider)) if args[1]=='plan' else ''
            with patch.object(p,'provider_readback'),patch.object(p,'prepare',side_effect=lambda provider,folder,env:folder),patch.object(p,'run',side_effect=fake_run):
                p.preview(provider,env)
            self.assertEqual([x[1] for x in seen],['init','validate','plan'])
            self.assertIn('-backend=false',seen[0])
            self.assertIn('-lock=false',seen[2]);self.assertNotIn('-out',seen[2])
            self.assertFalse(any('apply' in x or 'destroy' in x for args in seen for x in args[1:]))
    def test_workflow_no_upload_or_live_deployment(self):
        w=(p.ROOT.parent/p.WORKFLOW).read_text()
        self.assertNotIn('upload-artifact',w);self.assertNotIn('terraform apply',w);self.assertNotIn('secrets.',w)
        self.assertEqual(w.count('id-token: write'),2)
        self.assertIn('RAG_PREVIEW_PARENT_SHA',w)
if __name__=='__main__':unittest.main()
