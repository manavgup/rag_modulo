"""Private code-only AWS workflow. Fail closed, no raw tokens/logs, no public artifacts."""
from __future__ import annotations
import base64,datetime as dt,hashlib,importlib.util,json,os,pathlib,re,subprocess,sys,time,tarfile,tempfile,urllib.request,urllib.parse
from make_payload import build,verify_source,git as read_git
from render_cloud_init import render
from verify_plan import verify,EXPECTED
from policy_generator import scoped_policies
ROOT=pathlib.Path(__file__).resolve().parent
# In the actual combined checkout common modules live once at proof-pipeline/.
# The isolated candidate directory retains a byte-identical copy for stand-alone review/tests.
# Resolve by exact file path, never rely on cwd/PYTHONPATH or import Azure pipeline modules.
SHARED=ROOT.parent if ROOT.name=='aws' and ROOT.parent.name=='proof-pipeline' else ROOT
_evidence_spec=importlib.util.spec_from_file_location('rag_shared_collect_evidence',SHARED/'collect_evidence.py')
if _evidence_spec is None or _evidence_spec.loader is None:raise ImportError('Shared evidence module is missing')
_evidence=importlib.util.module_from_spec(_evidence_spec)
_evidence_spec.loader.exec_module(_evidence)
SCREEN,SECRET,TEXT=_evidence.SCREEN,_evidence.SECRET,_evidence.TEXT
_annual_spec=importlib.util.spec_from_file_location('rag_shared_annual',SHARED/'verify_annual_evidence.py')
_annual=importlib.util.module_from_spec(_annual_spec);_annual_spec.loader.exec_module(_annual)
REGION='ca-central-1'; RUN='code647aws'; ENV='rag-cloud-codeonly-aws-647'
PREFIX='proof/'+RUN+'/'; ROLE='rag-code647aws-deploy'; GUEST='rag-code647aws-guest'; FUNCTION='rag-code647aws-expiry-cleanup'; CONTROL='rag-code647aws-control'
HEX=re.compile('[0-9a-f]{64}'); COMMIT=re.compile('[0-9a-f]{40}')
def require(ok,msg):
    if not ok:raise ValueError(msg)
def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(',',':')).encode()
def sha(data):return hashlib.sha256(data).hexdigest()
def now():return dt.datetime.now(dt.timezone.utc)
def config(env=os.environ,retirement=False):
    c=json.loads(env['AWS_SCOPE_JSON'])
    fields={'repository','repository_id','owner_id','ref','environment','source_commit','account','ami','snapshot','expires_at','price_estimate_usd','price_checked_at','budget_ceiling_usd','subject','controller_code_sha256','region','vm_type','disk_gib','repository_visibility','environment_id','admins_bypass_disabled','source_review_sha256'}
    require(set(c)==fields,'Unexpected scope fields')
    require(re.fullmatch(r'manavgup/[A-Za-z0-9_.-]+',c['repository'])  and re.fullmatch('[1-9][0-9]*',c['repository_id']) and c['owner_id']=='22166641', 'Exact repository/owner required')
    require(c['repository_visibility'] in {'public','private'} and (c['repository_visibility']=='private' or (c['repository']=='manavgup/rag_modulo' and c['repository_id']=='796125713')),'Unexpected public repo')
    require(type(c['environment_id']) is int and c['environment_id']>0 and c['admins_bypass_disabled'] is True and HEX.fullmatch(c['source_review_sha256']),'Owner-approved actual environment and source safety review required')
    require(c['ref']=='refs/heads/proof/code-only-aws-647' and c['environment']==ENV and COMMIT.fullmatch(c['source_commit']),'Unexpected protected workflow context')
    require(c['region']==REGION and c['vm_type']=='m6a.4xlarge' and c['disk_gib']==150,'Unexpected infrastructure scope')
    require(re.fullmatch('[0-9]{12}',c['account']) and re.fullmatch('ami-[0-9a-f]{17}',c['ami']) and re.fullmatch('snap-[0-9a-f]{17}',c['snapshot']),'Unconfigured cloud identifiers')
    require(re.fullmatch(r'[A-Za-z0-9+/]{43}=',c['controller_code_sha256']),'Missing actual controller code digest')
    require(c['budget_ceiling_usd']==5 and type(c['price_estimate_usd']) in {int,float} and 0<c['price_estimate_usd']<=5,'Price projection exceeds authorized ceiling')
    require(re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',c['expires_at']),'Use exact UTC lease')
    end=dt.datetime.fromisoformat(c['expires_at']); age=(now()-dt.datetime.fromisoformat(c['price_checked_at'])).total_seconds()
    require(retirement or (90*60<=(end-now()).total_seconds()<=3*3600 and 0<=age<=86400),'Lease too short/long or stale price review')
    scoped_policies(c['account'],c['ami'],c['snapshot'],c['expires_at'],c['subject'],c['repository'],c['repository_id'])
    require(HEX.fullmatch(env.get('AWS_APPROVED_SCOPE_SHA256','')) and sha(canonical(c))==env['AWS_APPROVED_SCOPE_SHA256'],'Exact owner scope approval absent or drifted')
    return c
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k):return None
def https(url,token,limit=1024*1024):
    require(url.startswith('https://'),'HTTPS required')
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    headers={'Authorization':'Bearer '+token,'Accept':'application/json'}
    if url.startswith('https://api.github.com/'):headers.update({'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
    with op.open(urllib.request.Request(url,headers=headers),timeout=25) as r:
        data=r.read(limit+1);require(len(data)<=limit,'Oversized response');return json.loads(data)
def context(c,env=os.environ,claims=False):
    expected={'GITHUB_REPOSITORY':c['repository'],'GITHUB_REPOSITORY_ID':c['repository_id'],'GITHUB_REPOSITORY_OWNER_ID':c['owner_id'],'GITHUB_REF':c['ref'],'GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','GITHUB_SHA':c['source_commit'],'GITHUB_WORKFLOW_SHA':c['source_commit'],'GITHUB_WORKFLOW_REF':c['repository']+'/.github/workflows/aws-codeonly-proof.yml@'+c['ref']}
    require(all(env.get(k)==v for k,v in expected.items()),'Wrong branch, owner/repo, commit, event or retry')
    repo=https('https://api.github.com/repos/'+c['repository'],env['GH_TOKEN'])
    require(repo['private'] is (c['repository_visibility']=='private') and repo['visibility']==c['repository_visibility'] and repo['id']==int(c['repository_id']) and str(repo['owner']['id'])==c['owner_id'] and repo['full_name']==c['repository'],'Repository visibility/identity verification failed')
    env_path='https://api.github.com/repos/'+c['repository']+'/environments/'+ENV
    live_env=https(env_path,env['GH_TOKEN'])
    require(live_env['id']==c['environment_id'] and live_env['deployment_branch_policy']=={'protected_branches':False,'custom_branch_policies':True},'Wrong protected environment')
    if 'can_admins_bypass' in live_env:require(live_env['can_admins_bypass'] is False,'Admin bypass enabled')
    reviewers=[r for r in live_env['protection_rules'] if r['type']=='required_reviewers']
    require(len(reviewers)==1 and len(reviewers[0]['reviewers'])==1 and reviewers[0]['reviewers'][0]['type']=='User' and str(reviewers[0]['reviewers'][0]['reviewer']['id'])==c['owner_id'],'Actual sole-owner required-reviewer gate missing')
    branches=https(env_path+'/deployment-branch-policies?per_page=100',env['GH_TOKEN'])
    require(branches['total_count']==1 and len(branches['branch_policies'])==1 and branches['branch_policies'][0]['name']==c['ref'].removeprefix('refs/heads/') and branches['branch_policies'][0]['type']=='branch','Unexpected protected deployment branch/tag')
    # Verify source before obtaining OIDC. Draft mode additionally requires
    # exact protected artifact branches and an independently approved receipt.
    repo_root=pathlib.Path(env['GITHUB_WORKSPACE'])
    def branch_check(name,commit):
        result=https('https://api.github.com/repos/'+c['repository']+'/branches/'+urllib.parse.quote(name,safe=''),env['GH_TOKEN'])
        return result['name']==name and result['protected'] is True and result['commit']['sha']==commit
    verify_source(repo_root,c['source_commit'],public_safe=c['repository_visibility']=='public',review_sha=c['source_review_sha256'],proof_ref=c['ref'],branch_check=branch_check)
    if claims:
        endpoint=urllib.parse.urlsplit(env['ACTIONS_ID_TOKEN_REQUEST_URL']);host=endpoint.hostname or ''
        require(endpoint.scheme=='https' and endpoint.port in (None,443) and not endpoint.username and not endpoint.password and not endpoint.fragment and host.endswith('.actions.githubusercontent.com'),'Unexpected OIDC endpoint')
        query=urllib.parse.parse_qsl(endpoint.query,keep_blank_values=True);require(not any(k=='audience' for k,_ in query),'Unexpected OIDC audience')
        query.append(('audience','sts.amazonaws.com'))
        payload=https(urllib.parse.urlunsplit(endpoint._replace(query=urllib.parse.urlencode(query))),env['ACTIONS_ID_TOKEN_REQUEST_TOKEN'])
        token=payload['value'];part=token.split('.')[1];actual=json.loads(base64.urlsafe_b64decode(part+'='*((4-len(part)%4)%4)))
        claim={'iss':'https://token.actions.githubusercontent.com','aud':'sts.amazonaws.com','sub':c['subject'],'repository':c['repository'],'repository_id':c['repository_id'],'repository_owner_id':c['owner_id'],'repository_visibility':c['repository_visibility'],'environment':ENV,'ref':c['ref'],'sha':c['source_commit'],'workflow_sha':c['source_commit'],'workflow_ref':expected['GITHUB_WORKFLOW_REF'],'event_name':'push','run_attempt':'1','run_id':env['GITHUB_RUN_ID']}
        require(all(actual.get(k)==v for k,v in claim.items()),'Actual OIDC claims differ; do not authenticate AWS')
    print('Verified exact repository/commit and owner protection'+(' and actual protected OIDC claim' if claims else '')+'.')
def call(args,timeout=90,allow_missing=False):
    r=subprocess.run(args,capture_output=True,text=True,timeout=timeout,check=False)
    if r.returncode:
        if allow_missing and re.search(r'\((?:404|NoSuchKey|NotFound)\)',r.stderr):return None
        raise RuntimeError('Provider/local operation failed: '+args[0]); # never raw command or stderr
    return r.stdout
def aws(*args,region=REGION,missing=False,timeout=90):
    out=call(['aws','--region',region,'--output','json',*args],timeout,missing)
    return None if out is None else json.loads(out or '{}')
def bucket(c):return 'rag-code647aws-state-'+c['account']
def put(c,name,path):
    require(name in {'payload.tar.gz','plan.tfplan','plan-metadata.json'},'Unexpected CI write')
    aws('s3api','put-object','--bucket',bucket(c),'--key',PREFIX+name,'--body',str(path),'--if-none-match','*','--server-side-encryption','AES256','--expected-bucket-owner',c['account'])
def get(c,name,path,limit=128*1024*1024,missing=False):
    require(name in {'payload.tar.gz','plan.tfplan','plan-metadata.json','receipt.json','evidence.tar.gz','terraform.tfstate'},'Unexpected CI read')
    h=aws('s3api','head-object','--bucket',bucket(c),'--key',PREFIX+name,'--expected-bucket-owner',c['account'],missing=missing)
    if h is None:return False
    require(0<h['ContentLength']<=limit and h.get('ServerSideEncryption')=='AES256' and not path.exists(),'Object size/encryption/path unsafe')
    aws('s3api','get-object','--bucket',bucket(c),'--key',PREFIX+name,'--expected-bucket-owner',c['account'],str(path))
    require(path.stat().st_size==h['ContentLength'],'Downloaded object byte count changed');return True
def role_readback(c):
    a=c['account'];docs=scoped_policies(a,c['ami'],c['snapshot'],c['expires_at'],c['subject'],c['repository'],c['repository_id'])
    for kind,name in [('deploy',ROLE),('guest',GUEST),('expiry','rag-test-code647aws-expiry'),('cleanup','rag-code647aws-cleanup'),('invoke','rag-code647aws-invoke')]:
        r=aws('iam','get-role','--role-name',name)['Role']
        require(r['Arn']==f'arn:aws:iam::{a}:role/rag-modulo/{name}' and r['AssumeRolePolicyDocument']==docs[kind+'-trust'] and r['MaxSessionDuration']==(10800 if kind=='deploy' else 3600) and not r.get('PermissionsBoundary'),'Actual role drift or unexpected permissions boundary')
        att=aws('iam','list-attached-role-policies','--role-name',name)['AttachedPolicies'];inline=aws('iam','list-role-policies','--role-name',name)['PolicyNames']
        if kind=='deploy':
            expected={k:f'arn:aws:iam::{a}:policy/rag-modulo/rag-code647aws-{k}' for k in docs if k.startswith('deploy-') and k.endswith('-policy')}
            require(set(x['PolicyArn'] for x in att)==set(expected.values()) and not inline,'Extra deploy permissions')
            for k,arn in expected.items():
                p=aws('iam','get-policy','--policy-arn',arn)['Policy'];require(p['DefaultVersionId']=='v1','Policy version drift')
                require(aws('iam','get-policy-version','--policy-arn',arn,'--version-id','v1')['PolicyVersion']['Document']==docs[k],'Policy document drift')
        else:
            require(not att and inline==['rag-code647aws-'+kind],'Unexpected role policy')
            require(aws('iam','get-role-policy','--role-name',name,'--policy-name',inline[0])['PolicyDocument']==docs[kind+'-policy'],'Actual role policy drift')
    p=aws('iam','get-instance-profile','--instance-profile-name',GUEST)['InstanceProfile']
    require(p['Arn']==f'arn:aws:iam::{a}:instance-profile/rag-modulo/{GUEST}' and [x['Arn'] for x in p['Roles']]==[f'arn:aws:iam::{a}:role/rag-modulo/{GUEST}'],'Unexpected instance profile')
    p=aws('s3api','get-bucket-policy','--bucket',bucket(c),'--expected-bucket-owner',a)
    require(json.loads(p['Policy'])==docs['bucket-policy'],'Bucket policy drift')
def controller_empty(c,tmp):
    path=tmp/'controller-result.json';path.unlink(missing_ok=True)
    meta=aws('lambda','invoke','--function-name',FUNCTION,'--cli-binary-format','raw-in-base64-out','--payload',json.dumps({'mode':'verify','run_id':RUN}),str(path),timeout=120)
    observed=json.loads(path.read_text())
    require(meta.get('StatusCode')==200 and 'FunctionError' not in meta and observed.get('empty') is True and observed.get('account_verified') is True and observed.get('run_id')==RUN and not any(observed['counts'].values()),'Independent exact inventory not empty/verified')
def preflight(c,tmp):
    a=c['account'];b=bucket(c);e=dt.datetime.fromisoformat(c['expires_at'])
    require(90*60<=(e-now()).total_seconds()<=10800,'Too little time before approved expiry')
    identity=aws('sts','get-caller-identity')
    require(identity['Account']==a and identity['Arn']==f"arn:aws:sts::{a}:assumed-role/{ROLE}/rag-code647-{os.environ['GITHUB_RUN_ID']}",'Not exact protected AWS session')
    plan=aws('freetier','get-account-plan-state','--query','{accountId:accountId,accountPlanType:accountPlanType,accountPlanStatus:accountPlanStatus}',region='us-east-1')
    require(plan=={'accountId':a,'accountPlanType':'PAID','accountPlanStatus':'ACTIVE'},'PAID ACTIVE required; never upgrade here')
    offer=aws('ec2','describe-instance-type-offerings','--location-type','region','--filters','Name=instance-type,Values=m6a.4xlarge')
    require(any(x['InstanceType']=='m6a.4xlarge' and x['Location']==REGION for x in offer['InstanceTypeOfferings']),'Regional offering absent')
    require(aws('service-quotas','get-service-quota','--service-code','ec2','--quota-code','L-1216C47A')['Quota']['Value']>=16,'Insufficient regional quota')
    require(not aws('ec2','describe-instances','--filters','Name=instance-state-name,Values=pending,running,stopping,stopped,shutting-down')['Reservations'] and not aws('ec2','describe-capacity-reservations','--filters','Name=state,Values=active,pending')['CapacityReservations'],'Nonempty compute/capacity; review current quota usage')
    ims=aws('ec2','describe-images','--owners','099720109477','--image-ids',c['ami'])['Images'];require(len(ims)==1,'No pinned Canonical AMI')
    im=ims[0];require(im['ImageId']==c['ami'] and im['OwnerId']=='099720109477' and im['Name'].startswith('ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-') and im['Architecture']=='x86_64' and im['RootDeviceType']=='ebs' and im['State']=='available','Wrong AMI')
    roots=[x for x in im['BlockDeviceMappings'] if x['DeviceName']==im['RootDeviceName']]
    require(len(roots)==1 and roots[0]['Ebs']['SnapshotId']==c['snapshot'],'AMI snapshot differs')
    expected=['BlockPublicAcls','IgnorePublicAcls','BlockPublicPolicy','RestrictPublicBuckets'];block=aws('s3api','get-public-access-block','--bucket',b)['PublicAccessBlockConfiguration']
    require(set(block)==set(expected) and all(block.values()),'S3 public-access block incomplete')
    require(aws('s3api','get-bucket-encryption','--bucket',b)['ServerSideEncryptionConfiguration']['Rules'][0]['ApplyServerSideEncryptionByDefault']['SSEAlgorithm']=='AES256' and aws('s3api','get-bucket-versioning','--bucket',b)['Status']=='Enabled' and not aws('s3api','get-bucket-policy-status','--bucket',b)['PolicyStatus']['IsPublic'],'S3 private encryption/versioning proof missing')
    role_readback(c)
    f=aws('lambda','get-function-configuration','--function-name',FUNCTION)
    require(f['State']=='Active' and f['LastUpdateStatus']=='Successful' and f['CodeSha256']==c['controller_code_sha256'] and f['Role']==f'arn:aws:iam::{a}:role/rag-modulo/rag-code647aws-cleanup','Wrong independent controller')
    require(f['Environment']['Variables']=={'APPROVED_ACCOUNT_ID':a,'EXPIRY_UTC':c['expires_at'],'CLEANUP_NOT_BEFORE_UTC':(e-dt.timedelta(minutes=25)).strftime('%Y-%m-%dT%H:%M:%SZ')},'Controller lease differs')
    for name,mins in [('expire-first',25),('expire-retry',10)]:
        s=aws('scheduler','get-schedule','--group-name',CONTROL,'--name',name)
        require(s['State']=='ENABLED' and s['ScheduleExpressionTimezone']=='UTC' and s['ActionAfterCompletion']=='DELETE' and s['FlexibleTimeWindow']['Mode']=='OFF' and s['ScheduleExpression']==f"at({(e-dt.timedelta(minutes=mins)).strftime('%Y-%m-%dT%H:%M:%S')})",'Independent schedule not armed')
        target=s['Target']
        require(target['Arn']==f'arn:aws:lambda:{REGION}:{a}:function:{FUNCTION}' and target['RoleArn']==f'arn:aws:iam::{a}:role/rag-modulo/rag-code647aws-invoke' and json.loads(target['Input'])=={'mode':'cleanup','run_id':RUN},'Wrong independent target')
    controller_empty(c,tmp)
    print('Actual paid plan, quota/AMI, exact IAM trust/profile, private state and two independent expiry schedules verified.')
def tf(tmp,*args,timeout=300):
    return call([os.environ['TERRAFORM'],'-chdir='+str(ROOT/'terraform'),*args],timeout)
def init(c,tmp):
    require(json.loads(call([os.environ['TERRAFORM'],'version','-json']))['terraform_version']=='1.11.4','Wrong Terraform')
    os.environ['TF_DATA_DIR']=str(tmp/'tfdata');os.environ['TF_IN_AUTOMATION']='1'
    values={'bucket':bucket(c),'key':PREFIX+'terraform.tfstate','region':REGION,'encrypt':True,'use_lockfile':True,'workspace_key_prefix':PREFIX+'workspaces'}
    backend=tmp/'backend.hcl';backend.write_text('\n'.join(k+' = '+json.dumps(v) for k,v in values.items()))
    tf(tmp,'init','-input=false','-lockfile=readonly','-backend-config='+str(backend))
    require(tf(tmp,'workspace','show').strip()=='default','Unexpected Terraform workspace')
    tf(tmp,'validate')
def input_values(c,payload_sha):
    end=dt.datetime.fromisoformat(c['expires_at'])
    guest={'bucket':bucket(c),'source_commit':c['source_commit'],'payload_sha256':payload_sha,'lease_end':c['expires_at'],'work_deadline':(end-dt.timedelta(minutes=30)).strftime('%Y-%m-%dT%H:%M:%SZ')}
    return {'account_id':c['account'],'region':REGION,'run_id':RUN,'expires_at':c['expires_at'],'ubuntu_ami_id':c['ami'],'disk_size_gb':150,'instance_type':'m6a.4xlarge','cloud_init_b64':render(guest)}
def baseline_state(c,tmp,filename):
    path=tmp/filename
    if not get(c,'terraform.tfstate',path,16*1024*1024,missing=True):return None
    state=json.loads(path.read_text())
    require(state.get('resources')==[] and type(state.get('serial')) is int and isinstance(state.get('lineage'),str),'Existing durable state contains resources or invalid lineage')
    return sha(path.read_bytes())
def approved_plan(c,metadata,saved,approved):
    require(set(metadata)=={'scope_sha256','source_commit','payload_sha256','plan_sha256','run_id','baseline_state_sha256'} and metadata['scope_sha256']==sha(canonical(c)) and metadata['source_commit']==c['source_commit'] and metadata['run_id']==os.environ['GITHUB_RUN_ID'],'Saved plan scope/run drift')
    require(HEX.fullmatch(approved) and metadata['plan_sha256']==approved and sha(saved)==approved and HEX.fullmatch(metadata['payload_sha256']),'Exact owner-approved plan hash absent or differs')
    require(metadata['baseline_state_sha256'] is None or HEX.fullmatch(metadata['baseline_state_sha256']),'Invalid durable state baseline')
def plan(c,tmp):
    preflight(c,tmp)
    require(baseline_state(c,tmp,'initial-state.json') is None,'Previous durable state exists; no repeated plan')
    payload=tmp/'payload.tar.gz'
    manifest=json.loads(read_git(pathlib.Path(os.environ['GITHUB_WORKSPACE']),'show',c['source_commit']+':proof-pipeline/source-refs.json',raw=True))
    digest=build(pathlib.Path(os.environ['GITHUB_WORKSPACE']),payload,c['source_commit'],public_safe=c['repository_visibility']=='public',approved_product_commit=manifest['product']['commit'],review_sha=c['source_review_sha256'],proof_ref=c['ref']);put(c,'payload.tar.gz',payload)
    v=input_values(c,digest);vars=tmp/'run.tfvars.json';vars.write_bytes(canonical(v));init(c,tmp)
    saved=tmp/'plan.tfplan';tf(tmp,'plan','-input=false','-lock-timeout=15s','-var-file='+str(vars),'-out='+str(saved))
    summary=verify(json.loads(tf(tmp,'show','-json',str(saved))),v,now())
    meta={'scope_sha256':sha(canonical(c)),'source_commit':c['source_commit'],'payload_sha256':digest,'plan_sha256':sha(saved.read_bytes()),'run_id':os.environ['GITHUB_RUN_ID'],'baseline_state_sha256':baseline_state(c,tmp,'planned-state.json')}
    m=tmp/'plan-metadata.json';m.write_bytes(canonical(meta));put(c,'plan.tfplan',saved);put(c,'plan-metadata.json',m)
    print(json.dumps(summary,sort_keys=True));print('Exact approved-scope SHA256:',meta['scope_sha256']);print('Exact saved PLAN SHA256:',meta['plan_sha256'])
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write('## Review exact plan before protected apply\n'+json.dumps(summary)+'\n\nOwner must set AWS_APPROVED_PLAN_SHA256 to `'+meta['plan_sha256']+'` only after review.\n')
def evidence_check(receipt,path,c,metadata,product):
    require(set(receipt)=={'source_commit','payload_sha256','result','evidence_sha256','evidence_bytes'} and receipt['source_commit']==c['source_commit'] and receipt['payload_sha256']==metadata['payload_sha256'] and receipt['result']=='PASS','Guest receipt missing or red')
    data=path.read_bytes();require(len(data)==receipt['evidence_bytes'] and 0<len(data)<=128*1024*1024 and sha(data)==receipt['evidence_sha256'],'Evidence bytes/hash mismatch')
    require(_annual.verify_archive(path,'aws',product,c['source_commit'],True),'Full annual report evidence missing')
    print('PASS: four original reports, 748 pages; two collections; six actual UI assertions, independent storage/citations and screenshots verified. Teardown required.')
def poll(c,tmp,metadata):
    end=dt.datetime.fromisoformat(c['expires_at'])-dt.timedelta(minutes=30)
    path=tmp/'receipt.json'
    while now()<end:
        if get(c,'receipt.json',path,65536,missing=True):
            receipt=json.loads(path.read_text())
            get(c,'evidence.tar.gz',tmp/'evidence.tar.gz')
            manifest=json.loads(read_git(pathlib.Path(os.environ['GITHUB_WORKSPACE']),'show',c['source_commit']+':proof-pipeline/source-refs.json',raw=True))
            evidence_check(receipt,tmp/'evidence.tar.gz',c,metadata,manifest['product']['commit']);return
        time.sleep(20)
    raise RuntimeError('No genuine guest evidence before work deadline')
def cleanup(c,tmp,vars):
    d=tmp/'destroy.tfplan'
    tf(tmp,'plan','-destroy','-input=false','-lock-timeout=15s','-var-file='+str(vars),'-out='+str(d),timeout=120)
    j=tmp/'destroy.json';j.write_text(tf(tmp,'show','-json',str(d)))
    operation=call([sys.executable,str(ROOT/'verify_destroy.py'),str(j),c['expires_at']]).strip()
    require(operation in {'DELETE','ALREADY_EMPTY'},'Unknown destroy plan operation')
    if operation=='DELETE':tf(tmp,'apply','-input=false',str(d),timeout=480)
    if (tmp/'recorded-ids.json').exists():call([sys.executable,str(ROOT/'verify_exact_ids.py'),str(tmp/'recorded-ids.json')])
    controller_empty(c,tmp)
    print('Primary destroy and independent exact controller inventory verified empty; control resources remain for reviewed owner retirement.')
def apply(c,tmp):
    preflight(c,tmp)
    get(c,'plan-metadata.json',tmp/'plan-metadata.json',65536);get(c,'plan.tfplan',tmp/'plan.tfplan',16*1024*1024)
    meta=json.loads((tmp/'plan-metadata.json').read_text());saved=tmp/'plan.tfplan'
    approved_plan(c,meta,saved.read_bytes(),os.environ.get('AWS_APPROVED_PLAN_SHA256',''))
    require(baseline_state(c,tmp,'apply-state.json')==meta['baseline_state_sha256'],'Durable empty state changed since reviewed plan; repeated apply refused')
    get(c,'payload.tar.gz',tmp/'payload.tar.gz');require(sha((tmp/'payload.tar.gz').read_bytes())==meta['payload_sha256'],'Stored source payload digest differs')
    v=input_values(c,meta['payload_sha256']);vars=tmp/'run.tfvars.json';vars.write_bytes(canonical(v));init(c,tmp)
    verify(json.loads(tf(tmp,'show','-json',str(saved))),v,now())
    preflight(c,tmp)
    # No compute operation until exact local plan, protected owner approval, re-read actual scope and controller.
    try:
        tf(tmp,'apply','-input=false',str(saved),timeout=720)
        (tmp/'outputs.json').write_text(tf(tmp,'output','-json'))
        call([sys.executable,str(ROOT/'verify_live.py'),str(tmp)])
        poll(c,tmp,meta)
    finally:
        cleanup(c,tmp,vars)
def main():
    os.umask(0o077)
    phase=sys.argv[1] if len(sys.argv)==2 else ''
    try:
        c=config()
        if phase=='claims':context(c,claims=True);return
        require(phase in {'plan','apply'},'Unexpected phase')
        with tempfile.TemporaryDirectory(prefix='code647aws-') as tmp:
            (plan if phase=='plan' else apply)(c,pathlib.Path(tmp))
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError,AssertionError) as exc:
        # Avoid writing arbitrary provider contexts, tokens, signed request headers, plan/state, or evidence in public logs.
        print('CODE-ONLY PROOF STOPPED. Check the protected scope, provider preflight and exact prior gates; no success claimed.',file=sys.stderr)
        if phase=='apply':print('Independent scheduled cleanup must remain armed until target inventory confirmed empty.',file=sys.stderr)
        raise SystemExit(1) from None
if __name__=='__main__':main()
