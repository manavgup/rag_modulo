import copy, datetime as dt, json, unittest
from unittest.mock import MagicMock
from pathlib import Path
from policy_generator import scoped_policies
from cleanup_handler import execute, RUN
from verify_plan import verify, EXPECTED
A='123456789012'; AMI='ami-0123456789abcdef0'; SNAP='snap-0123456789abcdef0'
NOW=dt.datetime(2030,1,1,0,0,tzinfo=dt.timezone.utc); END='2030-01-01T02:00:00Z'
REPO='manavgup/rag_modulo'; REPOID='796125713'; DEPLOY_SUB='repo:'+REPO+':environment:rag-cloud-codeonly-aws-647'
TAGS={'Project':'rag-modulo','Purpose':'ephemeral-test','RunId':RUN,'ExpiresAt':END,'ManagedBy':'terraform'}
class Missing(Exception):
    response={'Error':{'Code':'ResourceNotFoundException'}}
def clients():
    ec=MagicMock(); ec.can_paginate.return_value=False
    for n,k in [('instances','Reservations'),('volumes','Volumes'),('vpcs','Vpcs'),('subnets','Subnets'),('internet_gateways','InternetGateways'),('route_tables','RouteTables'),('security_groups','SecurityGroups'),('key_pairs','KeyPairs')]:
        getattr(ec,'describe_'+n).return_value={k:[]}
    sched=MagicMock();sched.get_schedule.side_effect=Missing();sched.get_schedule_group.side_effect=Missing()
    sts=MagicMock();sts.get_caller_identity.return_value={'Account':A}
    return {'ec2':ec,'scheduler':sched,'sts':sts}
ENV={'APPROVED_ACCOUNT_ID':A,'EXPIRY_UTC':END,'CLEANUP_NOT_BEFORE_UTC':'2030-01-01T01:35:00Z'}
def fixture():
    v={'account_id':A,'region':'ca-central-1','run_id':RUN,'cloud_init_b64':'dGVzdA==','expires_at':END,'ubuntu_ami_id':AMI,'disk_size_gb':150,'instance_type':'m6a.4xlarge'}
    r={k:dict(tags_all=TAGS.copy()) for k in EXPECTED}
    r['aws_instance.test'].update(ami=AMI,instance_type='m6a.4xlarge',associate_public_ip_address=True,iam_instance_profile='rag-code647aws-guest',user_data_base64=v['cloud_init_b64'],disable_api_termination=False,instance_initiated_shutdown_behavior='terminate',ebs_optimized=True,monitoring=False,root_block_device=[dict(volume_size=150,volume_type='gp3',encrypted=True,delete_on_termination=True,iops=3000,throughput=125)],volume_tags=TAGS,metadata_options=[dict(http_tokens='required',http_put_response_hop_limit=1,instance_metadata_tags='disabled')])
    r['aws_vpc.test']['cidr_block']='10.79.0.0/24';r['aws_subnet.test'].update(cidr_block='10.79.0.0/26',map_public_ip_on_launch=False)
    for k,port,cidr in [('aws_vpc_security_group_egress_rule.http',80,'0.0.0.0/0'),('aws_vpc_security_group_egress_rule.https',443,'0.0.0.0/0')]:
        r[k].update(ip_protocol='tcp',from_port=port,to_port=port,cidr_ipv4=cidr)
    r['aws_scheduler_schedule.expiry'].update(name='terminate-instance',group_name='rag-test-'+RUN,schedule_expression='at('+END[:-1]+')',schedule_expression_timezone='UTC',state='ENABLED',action_after_completion='DELETE',target=[dict(arn='arn:aws:scheduler:::aws-sdk:ec2:terminateInstances',role_arn='arn:aws:iam::'+A+':role/rag-modulo/rag-test-'+RUN+'-expiry')])
    p={'errored':False,'applyable':True,'variables':{k:{'value':x} for k,x in v.items()},'resource_changes':[dict(address=k,type=EXPECTED[k],mode='managed',change=dict(actions=['create'],before=None,after=x)) for k,x in r.items()]}
    return p,v
class TestProof(unittest.TestCase):
    def test_policy(self):
        docs=scoped_policies(A,AMI,SNAP,END,DEPLOY_SUB,REPO,REPOID)
        for n,d in docs.items():
            s=json.dumps(d,separators=(',',':'))
            if n.startswith('deploy-') and 'trust' not in n:self.assertLess(len(s),6144)
            self.assertNotIn('AdministratorAccess',s)
            self.assertNotIn('iam:CreateRole',s)
        print('Generated policy documents:', sorted(docs))
    def test_wrong_subject(self):
        with self.assertRaises(ValueError):scoped_policies(A,AMI,SNAP,END,'repo:evil/repo:environment:rag-cloud-deploy-aws-647',REPO,REPOID)
    def test_verify_no_writes(self):
        c=clients();result=execute({'run_id':RUN,'mode':'verify'},c,ENV,NOW)
        self.assertTrue(result['empty']); c['ec2'].terminate_instances.assert_not_called()
    def test_early_cleanup(self):
        c=clients()
        with self.assertRaisesRegex(RuntimeError,'Too early'):execute({'run_id':RUN,'mode':'cleanup'},c,ENV,NOW)
        c['ec2'].terminate_instances.assert_not_called()
    def test_wrong_account(self):
        c=clients();c['sts'].get_caller_identity.return_value={'Account':'111111111111'}
        with self.assertRaisesRegex(RuntimeError,'Wrong cleanup account'):execute({'run_id':RUN,'mode':'verify'},c,ENV,NOW)
    def test_expired_empty(self):
        c=clients();result=execute({'run_id':RUN,'mode':'cleanup'},c,ENV,NOW+dt.timedelta(hours=2),lambda _:None);self.assertTrue(result['empty'])
    def test_bad_instance_type(self):
        c=clients(); c['ec2'].describe_instances.return_value={'Reservations':[{'Instances':[{'InstanceType':'m5.24xlarge','InstanceId':'i-bad','State':{'Name':'running'},'Tags':[{'Key':k,'Value':v} for k,v in TAGS.items()]}]}]}
        with self.assertRaisesRegex(RuntimeError,'Unexpected instance type'):execute({'run_id':RUN,'mode':'cleanup'},c,ENV,NOW+dt.timedelta(hours=2))
        c['ec2'].terminate_instances.assert_not_called()
    def test_cleanup_instance(self):
        c=clients(); row={'Reservations':[{'Instances':[{'InstanceType':'m6a.4xlarge','InstanceId':'i-test','State':{'Name':'running'},'Tags':[{'Key':k,'Value':v} for k,v in TAGS.items()]}]}]}
        c['ec2'].describe_instances.side_effect=[row]+[{'Reservations':[]}]*10
        result=execute({'run_id':RUN,'mode':'cleanup'},c,ENV,NOW+dt.timedelta(hours=2),lambda _:None)
        self.assertTrue(result['empty']);c['ec2'].terminate_instances.assert_called_once_with(InstanceIds=['i-test'])
    def test_valid_plan(self):
        p,v=fixture();self.assertEqual(verify(p,v,NOW)['resources'],12)
    def test_plan_negative(self):
        for addr,key,val in [('aws_instance.test','instance_type','m6a.24xlarge'),('aws_instance.test','key_name','unsafe'),('aws_instance.test','iam_instance_profile','other'),('aws_instance.test','user_data_base64','tamper'),('aws_security_group.test','ingress',[{'cidr':'0.0.0.0/0'}]),('aws_instance.test','root_block_device',[{'encrypted':False}]),('aws_scheduler_schedule.expiry','state','DISABLED')]:
            with self.subTest(addr=addr,key=key):
                p,v=fixture();next(x for x in p['resource_changes'] if x['address']==addr)['change']['after'][key]=val
                with self.assertRaises(ValueError):verify(p,v,NOW)
    def test_extra_resource(self):
        p,v=fixture();p['resource_changes'].append(dict(address='aws_instance.other',mode='managed'))
        with self.assertRaisesRegex(ValueError,'Unexpected resource'):verify(p,v,NOW)
    def test_expired(self):
        p,v=fixture()
        with self.assertRaisesRegex(ValueError,'Lease'):verify(p,v,NOW+dt.timedelta(hours=2))

class TransportTests(unittest.TestCase):
    def test_exact_guest_policy(self):
        d=scoped_policies(A,AMI,SNAP,END,DEPLOY_SUB,REPO,REPOID)
        guest=d['guest-policy'];allowed=[x for x in guest['Statement'] if x['Effect']=='Allow']
        self.assertEqual({x['Action'] for x in allowed},{'s3:GetObject','s3:PutObject'})
        self.assertTrue(allowed[0]['Resource'].endswith('/payload.tar.gz'))
        self.assertEqual({x.split('/')[-1] for x in allowed[1]['Resource']},{'receipt.json','evidence.tar.gz'})
        self.assertEqual(allowed[1]['Condition']['StringEquals'],{'s3:if-none-match':'*'})
        self.assertIn('NotAction',guest['Statement'][0])
        self.assertNotIn('ec2:AuthorizeSecurityGroupIngress',json.dumps(d['deploy-network-policy'])+json.dumps(d['deploy-compute-policy']))
        self.assertNotIn('ec2:ImportKeyPair',json.dumps(d))
    def test_guest_signed_keys(self):
        import guest_transport as g
        c={'bucket':'rag-code647aws-state-'+A}
        creds={'AccessKeyId':'ASIAFAKE','SecretAccessKey':'not-real','Token':'test-only'}
        req=g.signed(c,'receipt.json','PUT',creds,b'{}',NOW)
        headers={k.lower():v for k,v in req.header_items()}
        self.assertEqual(headers['if-none-match'],'*');self.assertEqual(headers['x-amz-server-side-encryption'],'AES256')
        self.assertTrue(req.full_url.endswith('/proof/code647aws/receipt.json'))
        self.assertIn('if-none-match',headers['authorization'])
        for key,m in [('terraform.tfstate','GET'),('evidence.tar.gz','GET'),('payload.tar.gz','PUT'),('../x','GET')]:
            with self.assertRaises(ValueError):g.signed(c,key,m,creds,b'',NOW)
    def test_payload_traversal(self):
        import tarfile,tempfile,io,guest_transport as g
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.tar.gz'
            with tarfile.open(p,'w:gz') as t:
                item=tarfile.TarInfo('../escaped');item.size=1;t.addfile(item,io.BytesIO(b'x'))
            with self.assertRaises(ValueError):g.unpack(p,Path(d)/'out')
            self.assertFalse((Path(d)/'escaped').exists())
    def test_cloudinit_limit_and_no_secret(self):
        import base64,render_cloud_init
        now=dt.datetime.now(dt.timezone.utc);end=now+dt.timedelta(hours=2)
        c={'bucket':'rag-code647aws-state-'+A,'source_commit':'a'*40,'payload_sha256':'b'*64,'lease_end':end.isoformat(),'work_deadline':(end-dt.timedelta(minutes=30)).isoformat()}
        raw=base64.b64decode(render_cloud_init.render(c))
        self.assertLess(len(raw),16*1024);self.assertIn(b'payload_sha256',raw);self.assertNotIn(
                    b'BEGIN '
                    b'PRIVATE KEY',raw)
        c['work_deadline']=now.isoformat()
        with self.assertRaises(ValueError):render_cloud_init.render(c)
    def test_exact_plan_approval(self):
        import pipeline,os
        c={'source_commit':'a'*40};data=b'fixture-plan';h=pipeline.sha(data);meta={'scope_sha256':pipeline.sha(pipeline.canonical(c)),'source_commit':'a'*40,'payload_sha256':'b'*64,'plan_sha256':h,'run_id':'123','baseline_state_sha256':None}
        from unittest.mock import patch
        with patch.dict(os.environ,{'GITHUB_RUN_ID':'123'}):
            pipeline.approved_plan(c,meta,data,h)
            with self.assertRaises(ValueError):pipeline.approved_plan(c,meta,b'tampered',h)
            with self.assertRaises(ValueError):pipeline.approved_plan(c,meta,data,'')
            bad=meta|{'run_id':'124'}
            with self.assertRaises(ValueError):pipeline.approved_plan(c,bad,data,h)
    def test_missing_plan_scope(self):
        import pipeline
        with self.assertRaises((KeyError,ValueError)):pipeline.config({})
    def test_cleanup_rejects_key(self):
        c=clients();c['ec2'].describe_key_pairs.return_value={'KeyPairs':[{'KeyPairId':'unexpected','Tags':[{'Key':k,'Value':v} for k,v in TAGS.items()]}]}
        with self.assertRaisesRegex(RuntimeError,'Unexpected tagged key'):execute({'run_id':RUN,'mode':'cleanup'},c,ENV,NOW+dt.timedelta(hours=2))
        c['ec2'].delete_key_pair.assert_not_called()

class GitPayloadTests(unittest.TestCase):
    def test_actual_git_public_safe_payload(self):
        import pathlib,subprocess,tempfile,tarfile,hashlib,make_payload as mp
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td);repo=folder/'repo';repo.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL,text=True).strip()
            git('init');git('config','user.email','test@example.invalid');git('config','user.name','test')
            (repo/'seed').write_text('synthetic');git('add','seed');git('commit','-m','main seed')
            seed=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}');git('update-ref','refs/remotes/origin/main',seed)
            refs={name:{'ref':'private-artifact-'+name,'commit':seed,'tree':tree} for name in ('product','proof','harness')}
            for f in mp.FILES:
                p=repo/'proof-pipeline'/('aws/run-guest-proof.sh' if f=='run-guest-proof.sh' else f);p.parent.mkdir(parents=True,exist_ok=True);p.write_text('aws synthetic worker' if f=='run-guest-proof.sh' else 'synthetic')
            (repo/'proof-pipeline/source-refs.json').write_text(json.dumps(refs))
            review={'decision':'APPROVED_REVIEWED_SOURCE_ONLY','security_review':'APPROVED','source_refs':refs,'public_safe':True}
            raw=json.dumps(review).encode();(repo/'proof-pipeline/source-review.json').write_bytes(raw)
            git('add','.');git('commit','-m','proof source');head=git('rev-parse','HEAD')
            (repo/'proof-pipeline/not-in-git-secret').write_text('fixture-secret')
            out=folder/'payload.tar.gz';mp.build(repo,out,head,public_safe=True,approved_product_commit=seed,review_sha=hashlib.sha256(raw).hexdigest())
            with tarfile.open(out) as t:
                self.assertEqual(set(t.getnames()),mp.FILES|{'private-source.bundle','source-manifest.json'})
                self.assertEqual(t.extractfile('run-guest-proof.sh').read(),b'aws synthetic worker')
            with self.assertRaises(ValueError):mp.build(repo,folder/'bad.tar.gz',head,public_safe=True,approved_product_commit=head,review_sha=hashlib.sha256(raw).hexdigest())
            with self.assertRaises(ValueError):mp.build(repo,folder/'bad2.tar.gz',head,public_safe=True,approved_product_commit=seed,review_sha='0'*64)
            # New proof commit exists but is not merged to main. Even an internally consistent
            # manifest and receipt cannot authorize an unmerged public product.
            refs['product'].update(commit=head,tree=git('rev-parse',head+'^{tree}'))
            review['source_refs']=refs
            raw=json.dumps(review).encode()
            (repo/'proof-pipeline/source-refs.json').write_text(json.dumps(refs))
            (repo/'proof-pipeline/source-review.json').write_bytes(raw)
            git('add','proof-pipeline/source-refs.json','proof-pipeline/source-review.json')
            git('commit','-m','unmerged candidate reference')
            with self.assertRaises(subprocess.CalledProcessError):mp.build(repo,folder/'bad3.tar.gz',git('rev-parse','HEAD'),public_safe=True,approved_product_commit=head,review_sha=hashlib.sha256(raw).hexdigest())

if __name__=='__main__':unittest.main()
