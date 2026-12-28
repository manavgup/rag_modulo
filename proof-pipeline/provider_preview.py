"""Nondeployable live-provider preview. Read-only identity, no product or cloud state."""
import argparse
import base64
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request

ROOT=pathlib.Path(__file__).resolve().parent
REPO='manavgup/rag_modulo'
WORKFLOW='.github/workflows/cloud-codeonly-provider-preview.yml'
AWS_EXPECTED={'aws_vpc.test','aws_subnet.test','aws_internet_gateway.test','aws_route_table.test','aws_route.internet','aws_route_table_association.test','aws_security_group.test','aws_vpc_security_group_egress_rule.http','aws_vpc_security_group_egress_rule.https','aws_instance.test','aws_scheduler_schedule_group.expiry','aws_scheduler_schedule.expiry'}
AZURE_EXPECTED={'azurerm_virtual_network.runner','azurerm_subnet.runner','azurerm_network_security_group.runner','azurerm_public_ip.runner','azurerm_network_interface.runner','azurerm_network_interface_security_group_association.runner','azurerm_linux_virtual_machine.runner','azurerm_dev_test_global_vm_shutdown_schedule.runner'}
UUID=r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'

def check(ok):
    if not ok:raise ValueError('Preview gate rejected input or result')

def context(provider,env):
    check(provider in ('aws','azure'))
    branch=f'refs/heads/proof/code-only-{provider}-647'
    expected=env.get('RAG_PREVIEW_EXPECTED_SHA','')
    check(re.fullmatch('[0-9a-f]{40}',expected) is not None)
    for k,v in {'GITHUB_REPOSITORY':REPO,'GITHUB_REF':branch,'GITHUB_REF_TYPE':'branch','GITHUB_SHA':expected,'GITHUB_WORKFLOW_SHA':expected,'GITHUB_WORKFLOW_REF':REPO+'/'+WORKFLOW+'@'+branch,'GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','PUSH_CREATED':'false','PUSH_FORCED':'false','PUSH_DELETED':'false'}.items():
        check(env.get(k)==v)
    check(env.get('RUNNER_DEBUG','0')!='1')
    return branch

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def read_json(url,token):
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/json'}),timeout=20) as response:
        raw=response.read(1024*1024+1);check(len(raw)<=1024*1024);return json.loads(raw)

def guard(provider,env=os.environ,reader=read_json):
    branch=context(provider,env)
    environment=f'rag-cloud-codeonly-{provider}-647'
    url='https://api.github.com/repos/'+REPO
    repo=reader(url,env['GH_TOKEN'])
    check(repo['full_name']==REPO and str(repo['id'])==env['GITHUB_REPOSITORY_ID'] and str(repo['owner']['id'])==env['GITHUB_REPOSITORY_OWNER_ID'])
    url+='/environments/'+environment
    actual=reader(url,env['GH_TOKEN'])
    check(actual.get('can_admins_bypass') is False and actual['deployment_branch_policy']=={'protected_branches':False,'custom_branch_policies':True})
    rules=[r for r in actual['protection_rules'] if r['type']=='required_reviewers']
    check(len(rules)==1 and len(rules[0]['reviewers'])==1 and rules[0]['reviewers'][0]['type']=='User' and str(rules[0]['reviewers'][0]['reviewer']['id'])==env['GITHUB_REPOSITORY_OWNER_ID'])
    branches=reader(url+'/deployment-branch-policies?per_page=100',env['GH_TOKEN'])
    check(branches['total_count']==1 and len(branches['branch_policies'])==1 and branches['branch_policies'][0]['name']==branch.removeprefix('refs/heads/') and branches['branch_policies'][0]['type']=='branch')
    audience='sts.amazonaws.com' if provider=='aws' else 'api://AzureADTokenExchange'
    token_url=urllib.parse.urlsplit(env['ACTIONS_ID_TOKEN_REQUEST_URL'])
    check(token_url.scheme=='https' and (token_url.hostname or '').endswith('.actions.githubusercontent.com') and token_url.port in (None,443) and not token_url.username and not token_url.password and not token_url.fragment)
    query=urllib.parse.parse_qsl(token_url.query,keep_blank_values=True)
    check(not any(k=='audience' for k,_ in query));query.append(('audience',audience))
    token=reader(urllib.parse.urlunsplit(token_url._replace(query=urllib.parse.urlencode(query))),env['ACTIONS_ID_TOKEN_REQUEST_TOKEN'])['value']
    parts=token.split('.');check(len(parts)==3 and bool(parts[2]))
    claim=json.loads(base64.urlsafe_b64decode(parts[1]+'='*(-len(parts[1])%4)))
    expected={'iss':'https://token.actions.githubusercontent.com','aud':audience,'sub':f'repo:{REPO}:environment:{environment}','repository':REPO,'repository_id':env['GITHUB_REPOSITORY_ID'],'repository_owner_id':env['GITHUB_REPOSITORY_OWNER_ID'],'environment':environment,'ref':branch,'ref_type':'branch','sha':env['GITHUB_SHA'],'workflow_sha':env['GITHUB_SHA'],'workflow_ref':env['GITHUB_WORKFLOW_REF'],'event_name':'push','run_attempt':'1','run_id':env['GITHUB_RUN_ID']}
    check(all(claim.get(k)==v for k,v in expected.items()))
    print('Protected owner-approved exact preview workflow and OIDC claims verified; token not logged.')

def run(args,*,cwd=None,env=None,allowed=(0,)):
    p=subprocess.run(args,cwd=cwd,env=env,capture_output=True,text=True,timeout=360)
    check(p.returncode in allowed)
    return p.stdout

def patch_one(text,old,new):
    check(text.count(old)==1)
    return text.replace(old,new,1)

def prepare(provider,folder,env):
    now=dt.datetime.now(dt.timezone.utc)
    expiry=(now+dt.timedelta(hours=2)).strftime('%Y-%m-%dT%H:%M:%SZ')
    inert=base64.b64encode(b'#cloud-config\n{}\n').decode()
    work=folder/'terraform'
    if provider=='aws':
        account=env['AWS_PREVIEW_ACCOUNT_ID'];ami=env['AWS_PREVIEW_AMI_ID']
        check(re.fullmatch('[0-9]{12}',account) and re.fullmatch('ami-[0-9a-f]{17}',ami))
        source=ROOT/'aws/terraform';work.mkdir(mode=0o700)
        for p in source.iterdir():
            if p.suffix=='.tf' or p.name=='.terraform.lock.hcl':shutil.copyfile(p,work/p.name)
        p=work/'versions.tf';p.write_text(patch_one(p.read_text(),'  backend "s3" {}\n',''))
        p=work/'expiration.tf';p.write_text(patch_one(p.read_text(),'data "aws_iam_role" "expiry" {\n  name = "${local.prefix}-expiry"\n}',''))
        p.write_text(patch_one(p.read_text(),'data.aws_iam_role.expiry.arn','"arn:aws:iam::${var.account_id}:role/rag-modulo/${local.prefix}-expiry"'))
        p=work/'main.tf';p.write_text(patch_one(p.read_text(),'    aws_vpc_security_group_egress_rule.https,\n    data.aws_iam_role.expiry','    aws_vpc_security_group_egress_rule.https'))
        values={'account_id':account,'region':'ca-central-1','run_id':'code647aws','expires_at':expiry,'ubuntu_ami_id':ami,'disk_size_gb':150,'instance_type':'m6a.4xlarge','cloud_init_b64':inert}
        print('AWS preview: actual caller/Canonical AMI data reads; expiry and guest roles are hypothetical exact references, not verified controls.')
    else:
        subscription=env['AZURE_PREVIEW_SUBSCRIPTION_ID'];version=env['AZURE_PREVIEW_IMAGE_VERSION']
        check(re.fullmatch(UUID,subscription) and re.fullmatch(r'\d+\.\d+\.\d+',version))
        run(['python3','-B',str(ROOT/'azure/make_terraform.py'),str(ROOT/'azure/terraform-base'),str(work)])
        (work/'backend.tf').unlink()
        key=folder/'inert-key'
        run(['ssh-keygen','-q','-t','ed25519','-N','','-C','preview-only','-f',str(key)])
        public=key.with_suffix('.pub').read_text().strip()
        key.unlink();key.with_suffix('.pub').unlink()
        values={'subscription_id':subscription,'run_id':'code647','location':'canadacentral','vm_size':'Standard_D16as_v5','disk_size_gb':150,'ubuntu_image_version':version,'admin_ssh_public_key':public,'expires_at':expiry,'guest_identity_id':f'/subscriptions/{subscription}/resourceGroups/rag-guard-code647/providers/Microsoft.ManagedIdentity/userAssignedIdentities/rag-guest-code647','bootstrap_cloud_init_b64':inert}
        print('Azure preview: actual target resource-group data read; guest identity is a hypothetical exact reference, not a verified control.')
    (work/'preview.tfvars.json').write_text(json.dumps(values))
    return work

def summarize(provider,raw):
    expected=AWS_EXPECTED if provider=='aws' else AZURE_EXPECTED
    seen=set();complete=False;summary=None
    for line in raw.splitlines():
        row=json.loads(line)
        if row.get('type')=='diagnostic' and row.get('diagnostic',{}).get('severity')=='error':raise ValueError('Provider preview reported an error')
        if row.get('type')=='planned_change':
            ch=row['change'];addr=ch['resource']['addr'];action=ch['action']
            check(action=='create' and addr in expected and addr not in seen);seen.add(addr)
        if row.get('type')=='change_summary':
            check(summary is None);summary=row['changes'];complete=True
    check(complete and seen==expected and summary['add']==len(expected) and summary['change']==0 and summary['remove']==0)
    return {'provider':provider,'status':'NONDEPLOYABLE_READ_ONLY_PREVIEW','creates':len(expected),'updates':0,'deletes':0,'planned_addresses':sorted(seen),'apply_executed':False,'application_acceptance':False,'saved_plan':False,'remote_state':False}

def provider_readback(provider,env):
    if provider=='aws':
        region=['--region','ca-central-1','--output','json','--no-cli-pager']
        def aws(*args):return json.loads(run(['aws',*(region if '--region' not in args else region[2:]),*args]))
        identity=aws('sts','get-caller-identity');check(identity['Account']==env['AWS_PREVIEW_ACCOUNT_ID'] and ':assumed-role/rag-code647aws-read-preview/' in identity['Arn'])
        plan=aws('freetier','get-account-plan-state','--region','us-east-1')
        check(plan['accountPlanType']=='PAID' and plan['accountPlanStatus']=='ACTIVE')
        quota=aws('service-quotas','get-service-quota','--service-code','ec2','--quota-code','L-1216C47A')
        check(quota['Quota']['Value']>=16)
        offering=aws('ec2','describe-instance-type-offerings','--location-type','region','--filters','Name=instance-type,Values=m6a.4xlarge')
        check(any(x['InstanceType']=='m6a.4xlarge' and x['Location']=='ca-central-1' for x in offering['InstanceTypeOfferings']))
        print('AWS read-only identity, active paid account, regional quota >=16, and m6a.4xlarge regional offering verified. Available capacity and actual expiry control not verified.')
    else:
        def az(*args):return json.loads(run(['az',*args,'--only-show-errors','-o','json']))
        identity=az('account','show');check(identity['id'].lower()==env['AZURE_PREVIEW_SUBSCRIPTION_ID'].lower() and identity['tenantId'].lower()==env['AZURE_PREVIEW_TENANT_ID'].lower() and identity['user']['type']=='servicePrincipal' and identity['user']['name'].lower()==env['AZURE_PREVIEW_CLIENT_ID'].lower())
        inventory=az('resource','list','--resource-group','rag-ephemeral-code647')
        check(len(inventory)==1 and inventory[0]['name']=='rag-plan-reader-code647' and inventory[0]['type'].lower()=='microsoft.managedidentity/userassignedidentities')
        print('Azure read-only identity and target inventory (one scoped reader identity, zero compute/network/disk) verified. Subscription-level SKU/quota and actual guest/expiry controls not verified by this role.')

def preview(provider,env=os.environ):
    context(provider,env)
    # Do not accept local static cloud credentials, Terraform CLI args or debug logging.
    check(not any(env.get(k) for k in ('ARM_CLIENT_SECRET','AZURE_STORAGE_KEY','AZURE_STORAGE_CONNECTION_STRING','AZURE_STORAGE_SAS_TOKEN','ARM_CLIENT_CERTIFICATE_PATH','AWS_SESSION_TOKEN_FILE','TF_LOG','TF_LOG_PATH')) and not any(k.startswith('TF_CLI_ARGS') and v for k,v in env.items()))
    provider_readback(provider,env)
    with tempfile.TemporaryDirectory(prefix='rag-preview-') as d:
        folder=pathlib.Path(d);work=prepare(provider,folder,env)
        tf=env['TERRAFORM'];e=dict(env);e.update(TF_IN_AUTOMATION='1',TF_INPUT='0')
        if provider=='azure':e.update(ARM_USE_CLI='true',ARM_SUBSCRIPTION_ID=env.get('AZURE_PREVIEW_SUBSCRIPTION_ID',''))
        run([tf,'init','-backend=false','-lockfile=readonly','-input=false','-no-color'],cwd=work,env=e)
        run([tf,'validate','-no-color'],cwd=work,env=e)
        raw=run([tf,'plan','-json','-input=false','-lock=false','-detailed-exitcode','-var-file=preview.tfvars.json'],cwd=work,env=e,allowed=(2,))
        result=summarize(provider,raw)
        check(not any(work.glob('*.tfstate*')))
        print(json.dumps(result,sort_keys=True))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('phase',choices=['guard','preview']);p.add_argument('provider',choices=['aws','azure']);a=p.parse_args()
    try:(guard if a.phase=='guard' else preview)(a.provider)
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):
        raise SystemExit('READ-ONLY PROVIDER PREVIEW BLOCKED; no apply or source payload. Raw provider details suppressed.') from None
