"""Private GitHub Actions Azure code-only proof. Default is offline/unconfigured failure.
All Azure mutations require protected OIDC + owner scope and (for apply) exact plan.
Never logs tokens, raw provider output, private config, raw plan, or account IDs.
"""
from __future__ import annotations
import argparse,base64,importlib.util,datetime as dt,hashlib,json,os,pathlib,re,subprocess,sys,tarfile,time,urllib.parse,urllib.request
import scope_contract as s
import guest_transport as guest
import make_payload,make_terraform,render_cloud_init,validate_plan
from expiry_controller import allowed_ids

ROOT=pathlib.Path(__file__).resolve().parent
SHARED=ROOT.parent if ROOT.name=="azure" and ROOT.parent.name=="proof-pipeline" else ROOT
_evidence_spec=importlib.util.spec_from_file_location("rag_shared_collect_evidence_azure",SHARED/"collect_evidence.py")
_evidence=importlib.util.module_from_spec(_evidence_spec);_evidence_spec.loader.exec_module(_evidence)
SCREEN,TEXT,SECRET=_evidence.SCREEN,_evidence.TEXT,_evidence.SECRET
_annual_spec=importlib.util.spec_from_file_location('rag_shared_annual_azure',SHARED/'verify_annual_evidence.py')
_annual=importlib.util.module_from_spec(_annual_spec);_annual_spec.loader.exec_module(_annual)
UTC=dt.timezone.utc
WORKFLOW='.github/workflows/azure-codeonly-proof.yml'
AUTO='2023-11-01'
PLAN='exact-plan.tfplan'; REVIEW='exact-plan-review.json'; STATE='exact-proof.tfstate'
REQUIRED={'repository','repository_id','owner_id','repository_private','public_source_repository','ref','environment','source_commit','measured_subject','subscription','tenant_id','deploy_client_id','guest_client_id','deploy_principal_id','guest_principal_id','cleanup_principal_id','controller_job_id','storage_account','target','guard','guest_identity_name','region','vm_size','disk_gib','image_version','app_ingress','ssh_ingress','static_cloud_credentials','expires_at','work_deadline','cleanup_at','fresh_price_evidence_usd','ceiling_usd','pricing_checked_at','quota_checked_at','available_vcpus','sku_restrictions','owner_role_receipt_sha256','source_classification','approved_product_commit','security_review_sha256','owner_no_admin_bypass_verified','evidence_reader_principal_id','evidence_reader_principal_type','subscription_inventory_before_sha256'}

def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(pathlib.Path(p).read_text())
def write(p,x):
    with os.fdopen(os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:f.write(canonical(x))
def at(x):return dt.datetime.strptime(x,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=UTC)
def now():return dt.datetime.now(UTC)
def check(ok,msg):s.check(ok,msg)

def config(env=os.environ):
    check(env.get('PROOF_CONFIG_JSON') and env.get('PROOF_CONFIG_SHA256') and env.get('PROOF_EXPECTED_SHA'),'Proof not configured; no cloud access')
    c=json.loads(env['PROOF_CONFIG_JSON']);check(set(c)==REQUIRED,'Unexpected/missing private proof configuration fields')
    check(sha(canonical(c))==env['PROOF_CONFIG_SHA256'] and c['source_commit']==env['PROOF_EXPECTED_SHA'],'Independent owner-approved scope/commit mismatch')
    check(type(c['repository_private']) is bool and c['source_classification']==('PRIVATE_REVIEWED_SOURCE' if c['repository_private'] else 'PUBLIC_REVIEWED_SOURCE') and (c['repository_private'] != (c['repository']==c['public_source_repository'])) and c['ref']=='refs/heads/proof/code-only-azure-647','Unauthorized source classification or ref')
    check(s.HEX40.fullmatch(c['approved_product_commit']) and s.HEX64.fullmatch(c['security_review_sha256']) and c['owner_no_admin_bypass_verified'] is True,'Approved source review and no-bypass verification required')
    check(c['target']==s.TARGET and c['guard']==s.GUARD and c['guest_identity_name']==s.GUEST and c['region']==s.REGION and c['vm_size']=='Standard_D16as_v5' and c['disk_gib']==150,'Wrong compute scope')
    check(all(s.UUID.fullmatch(c[k]) for k in ('subscription','tenant_id','deploy_client_id','guest_client_id','deploy_principal_id','guest_principal_id','cleanup_principal_id','controller_job_id')),'Invalid owner-reviewed identity IDs')
    check(len({c['deploy_client_id'],c['guest_client_id'],c['deploy_principal_id'],c['guest_principal_id'],c['cleanup_principal_id']})==5,'Identity separation failed')
    check(guest.ACCOUNT.fullmatch(c['storage_account']) and s.HEX64.fullmatch(c['owner_role_receipt_sha256']) and s.HEX64.fullmatch(c['subscription_inventory_before_sha256']) and re.fullmatch(r'\d+\.\d+\.\d+',c['image_version']),'Missing exact storage/roles/image')
    end=at(c['expires_at']);check(end-at(c['cleanup_at'])==dt.timedelta(minutes=20) and end-at(c['work_deadline'])==dt.timedelta(minutes=30),'Wrong independent cleanup reserve')
    check(c['available_vcpus']>=16 and c['sku_restrictions']==[] and 0<c['fresh_price_evidence_usd']<=c['ceiling_usd']<=5,'Owner quota/SKU/budget gate failed')
    check((c['evidence_reader_principal_id'] is None and c['evidence_reader_principal_type'] is None) or (s.UUID.fullmatch(c['evidence_reader_principal_id']) and c['evidence_reader_principal_type'] in ('User','ServicePrincipal') and c['evidence_reader_principal_id'] not in (c['deploy_principal_id'],c['guest_principal_id'],c['cleanup_principal_id'])),'Optional evidence reader must be independent and exactly approved')
    check(c['app_ingress']==[] and c['ssh_ingress']==[] and c['static_cloud_credentials'] is False,'Unexpected ingress or credentials')
    return c

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

def get_json(url,token):
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token,'Accept':'application/json'})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as response:return json.loads(response.read(1024*1024))

def verify_environment(c,env,reader):
    base='https://api.github.com/repos/'+c['repository']+'/environments/'+urllib.parse.quote(c['environment'],safe='')
    actual=reader(base,env['GH_TOKEN']);rules=actual['protection_rules']
    reviewers=[r for r in rules if r.get('type')=='required_reviewers']
    check(len(reviewers)==1 and len(reviewers[0]['reviewers'])==1 and reviewers[0]['reviewers'][0]['type']=='User' and str(reviewers[0]['reviewers'][0]['reviewer']['id'])==c['owner_id'],'Actual sole owner review protection missing; private GitHub plan may not support it')
    check(actual['deployment_branch_policy']=={'protected_branches':False,'custom_branch_policies':True},'Exact environment branch policy absent')
    check(actual.get('can_admins_bypass',False) is False and c['owner_no_admin_bypass_verified'] is True,'Admin bypass not independently disabled')
    p=reader(base+'/deployment-branch-policies?per_page=100',env['GH_TOKEN'])
    check(p['total_count']==1 and len(p['branch_policies'])==1 and p['branch_policies'][0]['name']=='proof/code-only-azure-647' and p['branch_policies'][0]['type']=='branch','Exact branch-only environment restriction missing')


def verify_source_context(c,env=os.environ,reader=get_json):
    def branch_check(name,commit):
        result=reader('https://api.github.com/repos/'+c['repository']+'/branches/'+urllib.parse.quote(name,safe=''),env['GH_TOKEN'])
        return result['name']==name and result['protected'] is True and result['commit']['sha']==commit
    return make_payload.verify_source(pathlib.Path(env['GITHUB_WORKSPACE']),c['source_commit'],public_safe=not c['repository_private'],approved_product_commit=c['approved_product_commit'],review_sha=c['security_review_sha256'],proof_ref=c['ref'],branch_check=branch_check)

def verify_context(c,env=os.environ,reader=get_json):
    exact={'GITHUB_REPOSITORY':c['repository'],'GITHUB_REPOSITORY_ID':c['repository_id'],'GITHUB_REPOSITORY_OWNER_ID':c['owner_id'],'GITHUB_REF':c['ref'],'GITHUB_REF_TYPE':'branch','GITHUB_EVENT_NAME':'push','GITHUB_RUN_ATTEMPT':'1','GITHUB_SHA':c['source_commit'],'GITHUB_WORKFLOW_SHA':c['source_commit'],'GITHUB_WORKFLOW_REF':c['repository']+'/'+WORKFLOW+'@'+c['ref']}
    check(all(env.get(k)==v for k,v in exact.items()) and env.get('GITHUB_RUN_ID','').isdigit() and env.get('RUNNER_DEBUG','0')!='1','Unauthorized workflow execution context')
    check(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',c['repository']) is not None,'Unexpected repository name')
    repo=reader('https://api.github.com/repos/'+c['repository'],env['GH_TOKEN'])
    check(repo['private'] is c['repository_private'] and repo['id']==int(c['repository_id']) and str(repo['owner']['id'])==c['owner_id'],'Actual repository visibility/identity mismatch')
    verify_environment(c,env,reader)
    endpoint=urllib.parse.urlsplit(env['ACTIONS_ID_TOKEN_REQUEST_URL']);host=endpoint.hostname or ''
    check(endpoint.scheme=='https' and endpoint.port in (None,443) and not endpoint.username and not endpoint.password and not endpoint.fragment and host.endswith('.actions.githubusercontent.com'),'Unexpected GitHub OIDC endpoint')
    query=urllib.parse.parse_qsl(endpoint.query,keep_blank_values=True);check(not any(k=='audience' for k,_ in query),'Unexpected OIDC audience')
    query.append(('audience','api://AzureADTokenExchange'))
    jwt=reader(urllib.parse.urlunsplit(endpoint._replace(query=urllib.parse.urlencode(query))),env['ACTIONS_ID_TOKEN_REQUEST_TOKEN'])['value']
    parts=jwt.split('.');check(len(parts)==3 and bool(parts[2]),'Invalid actual token shape');payload=parts[1];claims=json.loads(base64.urlsafe_b64decode(payload+'='*(-len(payload)%4)))
    check(claims.get('ref_type')=='branch' and claims.get('workflow_ref')==exact['GITHUB_WORKFLOW_REF'] and claims.get('run_id')==env['GITHUB_RUN_ID'],'Unexpected actual workflow/run claim')
    keys={'repository','repository_id','repository_owner_id','ref','event_name','run_attempt','sha','workflow_sha','environment','sub','iss','aud'}
    s.verify_context({k:claims.get(k) for k in keys},c,repo,c['measured_subject'])
    print('Actual approved visibility, required owner reviewer, exact branch and protected OIDC claim verified.')

class Runner:
    def call(self,args,*,env=None,timeout=120):
        p=subprocess.run(args,capture_output=True,text=True,env=env,timeout=timeout)
        check(p.returncode==0,'Private command failed: '+pathlib.Path(args[0]).name)
        return p.stdout
    def az(self,*a):return self.call(['az',*a,'--only-show-errors','-o','json'])
    def azj(self,*a):return json.loads(self.az(*a))

def check_login(r,c):
    check(not any(os.environ.get(k) for k in ('AZURE_STORAGE_KEY','AZURE_STORAGE_CONNECTION_STRING','AZURE_STORAGE_SAS_TOKEN','ARM_CLIENT_SECRET','ARM_CLIENT_CERTIFICATE_PATH','ARM_CLIENT_CERTIFICATE_PASSWORD')),'Static credentials refused')
    x=r.azj('account','show')
    check(x['id'].lower()==c['subscription'] and x['tenantId'].lower()==c['tenant_id'] and x['state']=='Enabled' and x['user']['type']=='servicePrincipal' and x['user']['name'].lower()==c['deploy_client_id'],'Actual Azure OIDC identity mismatch')

def scope(c):return f"/subscriptions/{c['subscription']}/resourceGroups/{s.TARGET}"
def guard(c):return f"/subscriptions/{c['subscription']}/resourceGroups/{s.GUARD}"
def storage(c):return guard(c)+f"/providers/Microsoft.Storage/storageAccounts/{c['storage_account']}"
def auto(c):return guard(c)+f'/providers/Microsoft.Automation/automationAccounts/{s.CLEANUP}'

def runbook(c,mode):
    fixed={k:c[k] for k in ('subscription','target','region','cleanup_at','expires_at')}
    return (ROOT/'expiry_controller.py').read_text()+'\nembedded_run('+repr(fixed)+', '+repr(mode)+')\n'

def schedules(c):
    def ceil(t):
        f=t.replace(second=0,microsecond=0);return f if f==t else f+dt.timedelta(minutes=1)
    p=ceil(at(c['cleanup_at']));q=ceil(at(c['expires_at'])-dt.timedelta(minutes=10))
    check(at(c['cleanup_at'])<=p<q<at(c['expires_at']),'Unsafe normalized schedules');return {'expiry-primary':p,'expiry-retry':q}

def actual_controller(r,c):
    prefix=auto(c)
    def get(t):return r.azj('rest','--method','get','--url','https://management.azure.com'+prefix+t+'?api-version='+AUTO)
    a=get('');check(a['identity']['principalId'].lower()==c['cleanup_principal_id'] and a['identity']['type']=='SystemAssigned','Cleanup identity drift')
    for mode in ('preflight','cleanup'):
        rb='/runbooks/expiry-'+mode;check(get(rb)['properties']['state']=='Published','Independent expiry runbook not published')
        content=r.az('rest','--method','get','--url','https://management.azure.com'+prefix+rb+'/content?api-version='+AUTO)
        try:
            obj=json.loads(content)
            if isinstance(obj,str):content=obj
        except ValueError:pass
        check(sha(content.encode())==sha(runbook(c,mode).encode()),'Actual expiry code drift')
    for n,when in schedules(c).items():
        p=get('/schedules/'+n)['properties'];check(p['isEnabled'] is True and p['frequency']=='OneTime' and dt.datetime.fromisoformat(p['startTime'].replace('Z','+00:00'))==when and dt.datetime.fromisoformat(p['nextRun'].replace('Z','+00:00'))==when,'Independent expiry schedule drift')
    x=get('/jobSchedules');check(not x.get('nextLink') and sorted(y['properties']['schedule']['name'] for y in x['value'] if y['properties']['runbook']['name']=='expiry-cleanup')==['expiry-primary','expiry-retry'],'Independent exact scheduled job links missing')
    j='/jobs/'+c['controller_job_id'];p=get(j)['properties'];check(p['status']=='Completed' and p['runbook']['name']=='expiry-preflight','Actual independent empty-group preflight absent')
    output=r.az('rest','--method','get','--url','https://management.azure.com'+prefix+j+'/output?api-version='+AUTO);result=json.loads(output);result=json.loads(result) if isinstance(result,str) else result
    check(result=={'result':'EMPTY_GROUP_READ_ONLY_VERIFIED','target':s.TARGET,'cleanup_at':c['cleanup_at'],'expires_at':c['expires_at'],'resource_count':0},'Actual controller preflight output mismatch')

def storage_private(r,c):
    x=r.azj('storage','account','show','--name',c['storage_account'],'--resource-group',s.GUARD,'--subscription',c['subscription'])
    check(x['id'].lower()==storage(c).lower() and x['allowBlobPublicAccess'] is False and x['allowSharedKeyAccess'] is False and x['minimumTlsVersion']=='TLS1_2' and x.get('enableHttpsTrafficOnly',x.get('supportsHttpsTrafficOnly')) is True and x['encryption']['services']['blob']['enabled'] is True and x['provisioningState']=='Succeeded','Private AAD-only storage not proved')
    for name in s.CONTAINERS.values():
        expected=storage(c)+'/blobServices/default/containers/'+name
        x=r.azj('rest','--method','get','--url','https://management.azure.com'+expected+'?api-version=2023-05-01')
        check(x['id'].lower()==expected.lower() and x['properties'].get('publicAccess') in ('None','none',None),'Private container scope mismatch')

def empty_group(r,c):
    x=r.azj('group','show','--name',s.TARGET,'--subscription',c['subscription'])
    check(x['id'].lower()==scope(c).lower() and x['location']==s.REGION,'Target group mismatch')
    check(r.azj('resource','list','--resource-group',s.TARGET,'--subscription',c['subscription'])==[],'Target not empty')

def prereq(r,c,*,apply=False):
    check_login(r,c)
    check(0<(at(c['work_deadline'])-now()).total_seconds()<=9000 and (at(c['expires_at'])-now()).total_seconds()<=10800,'Lease expired or too long')
    check(0<=(now()-at(c['pricing_checked_at'])).total_seconds()<=86400 and 0<=(now()-at(c['quota_checked_at'])).total_seconds()<=3600,'Owner price/quota evidence stale')
    if apply:check((at(c['work_deadline'])-now()).total_seconds()>=5400,'Insufficient actual work time before cleanup reserve')
    empty_group(r,c);storage_private(r,c);actual_controller(r,c)
    print('Actual Azure identity, empty target, AAD-only storage, both independent expiry jobs and owner price/quota gates verified.')

def blob_args(c,kind):return ('--account-name',c['storage_account'],'--container-name',s.CONTAINERS[kind],'--auth-mode','login')
def exists(r,c,kind,name):
    x=r.azj('storage','blob','exists',*blob_args(c,kind),'--name',name);check(type(x.get('exists')) is bool,'Blob existence not verified');return x['exists']
def upload(r,c,kind,name,path):
    check(not exists(r,c,kind,name),'Private blob already exists; no overwrite')
    r.az('storage','blob','upload',*blob_args(c,kind),'--name',name,'--file',str(path),'--overwrite','false');check(exists(r,c,kind,name),'Private blob write not confirmed')
def download(r,c,kind,name,path):
    check(not path.exists() and exists(r,c,kind,name),'Private approved blob absent or local collision')
    r.az('storage','blob','download',*blob_args(c,kind),'--name',name,'--file',str(path),'--overwrite','false');os.chmod(path,0o600)

def workdir():
    base=pathlib.Path(os.environ['RUNNER_TEMP']).resolve(strict=True);p=base/'ragproof-code647';p.mkdir(mode=0o700,exist_ok=True);check(not p.is_symlink() and p.stat().st_uid==os.getuid() and p.stat().st_mode&0o077==0,'Private runner workdir invalid');return p

def tfenv(c,meta):
    data={k:v for k,v in os.environ.items() if k in ('PATH','HOME','LANG','LC_ALL','AZURE_CONFIG_DIR','SSL_CERT_FILE','SSL_CERT_DIR','REQUESTS_CA_BUNDLE','CURL_CA_BUNDLE','TMPDIR')}
    guest_id=guard(c)+f'/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{s.GUEST}'
    data.update(ARM_USE_CLI='true',ARM_SUBSCRIPTION_ID=c['subscription'],TF_IN_AUTOMATION='1',TF_VAR_subscription_id=c['subscription'],TF_VAR_run_id='code647',TF_VAR_vm_size='Standard_D16as_v5',TF_VAR_disk_size_gb='150',TF_VAR_ubuntu_image_version=c['image_version'],TF_VAR_admin_ssh_public_key=meta['admin_public_key'],TF_VAR_expires_at=c['expires_at'],TF_VAR_guest_identity_id=guest_id,TF_VAR_bootstrap_cloud_init_b64=meta['cloud_init_b64'])
    return data

def tf(r,c,w,meta,*args):return r.call(['terraform','-chdir='+str(w/'tf'),*args],env=tfenv(c,meta),timeout=900)
def init(r,c,w,meta):
    make_terraform.adapt(ROOT/'terraform-base',w/'tf')
    tf(r,c,w,meta,'init','-input=false','-lockfile=readonly',*[f'-backend-config={k}={v}' for k,v in {'storage_account_name':c['storage_account'],'container_name':s.CONTAINERS['state'],'key':STATE,'use_azuread_auth':'true','use_cli':'true','lookup_blob_endpoint':'false'}.items()]);tf(r,c,w,meta,'validate')

def output(k,v):
    check(re.fullmatch('[0-9a-f]{64}',v) is not None,'Unsafe digest output')
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write(k+'='+v+'\n')

def effective_scope(c,meta):return sha(canonical({'config_sha256':sha(canonical(c)),'payload_sha256':meta['payload_sha256'],'cloud_init_sha256':meta['cloud_init_sha256'],'admin_public_key_sha256':sha(meta['admin_public_key'].encode()),'source_commit':c['source_commit']}))

def guest_config(c,payload_sha):return {'account':c['storage_account'],'client_id':c['guest_client_id'],'payload_sha256':payload_sha,'source_commit':c['source_commit'],'lease_end':c['expires_at'],'work_deadline':c['work_deadline']}

def verify_meta(c,m):
    check(set(m)=={'payload_sha256','cloud_init_b64','cloud_init_sha256','admin_public_key','scope_sha256','plan_sha256','baseline_state_sha256'},'Unexpected plan review metadata')
    gc=guest_config(c,m['payload_sha256']);raw=render_cloud_init.data(gc,(ROOT/'guest_transport.py').read_text())
    check((m["baseline_state_sha256"] is None or s.HEX64.fullmatch(m["baseline_state_sha256"])) and s.HEX64.fullmatch(m['payload_sha256']) and sha(raw)==m['cloud_init_sha256'] and base64.b64encode(raw).decode()==m['cloud_init_b64'],'Exact approved cloud-init drift')
    check(re.fullmatch(r'ssh-ed25519 [A-Za-z0-9+/=]+(?: [^\r\n]+)?',m['admin_public_key']) and m['scope_sha256']==effective_scope(c,m),'Exact plan scope digest drift')

def baseline(r,c,w,name):
    if not exists(r,c,'state',STATE):return None
    path=w/name;download(r,c,'state',STATE,path)
    raw=read(path);check(raw.get('resources')==[] and type(raw.get('serial')) is int and isinstance(raw.get('lineage'),str),'Existing durable state contains resources or invalid lineage')
    return sha(path.read_bytes())

def plan(r,c,w):
    prereq(r,c)
    check(not exists(r,c,'state',STATE) and not exists(r,c,'state',PLAN) and not exists(r,c,'state',REVIEW),'Previous state/plan exists; no rerun')
    payload=w/'payload.tar.gz';p_sha=make_payload.build(pathlib.Path(os.environ['GITHUB_WORKSPACE']),payload,c['source_commit'],public_safe=not c['repository_private'],approved_product_commit=c['approved_product_commit'],review_sha=c['security_review_sha256'],proof_ref=c['ref'])
    cfg={**c,'payload_sha256':p_sha};s.scope(cfg,now());gc=guest_config(c,p_sha)
    upload(r,c,'payload',guest.payload_name(gc),payload)
    raw=render_cloud_init.data(gc,(ROOT/'guest_transport.py').read_text());key=w/'unused-key'
    try:r.call(['ssh-keygen','-q','-t','ed25519','-N','','-C','disposable-no-inbound','-f',str(key)]);pub=key.with_suffix('.pub').read_text().strip()
    finally:
        if key.exists():key.unlink()
    m={'payload_sha256':p_sha,'cloud_init_b64':base64.b64encode(raw).decode(),'cloud_init_sha256':sha(raw),'admin_public_key':pub};m['scope_sha256']=effective_scope(c,m)
    init(r,c,w,m);saved=w/PLAN;tf(r,c,w,m,'plan','-input=false','-lock-timeout=30s','-out='+str(saved));m['plan_sha256']=sha(saved.read_bytes());m['baseline_state_sha256']=baseline(r,c,w,'baseline-plan.private.json');verify_meta(c,m)
    validate_plan.validate(json.loads(tf(r,c,w,m,'show','-json',str(saved))),c,m['cloud_init_sha256'])
    write(w/REVIEW,m);upload(r,c,'state',PLAN,saved);upload(r,c,'state',REVIEW,w/REVIEW)
    output('plan_sha256',m['plan_sha256']);output('scope_sha256',m['scope_sha256']);print('Actual exact plan and scope SHA256:',m['plan_sha256'],m['scope_sha256']);print('Plan only: one approved VM/disk, deny all inbound; no compute applied. STOP for owner exact plan approval.')

def approval(c,m,saved,env=os.environ):
    check(env.get('OWNER_APPROVED_PLAN_SHA256')==env.get('PLANNED_SHA256')==m['plan_sha256'] and env.get('OWNER_APPROVED_SCOPE_SHA256')==env.get('PLANNED_SCOPE_SHA256')==m['scope_sha256'],'Owner exact plan/scope approval absent or stale')
    check(s.HEX64.fullmatch(m['plan_sha256']) and sha(saved.read_bytes())==m['plan_sha256'],'Saved plan digest mismatch')

def apply(r,c,w):
    prereq(r,c,apply=True)
    download(r,c,'state',REVIEW,w/REVIEW);download(r,c,'state',PLAN,w/PLAN);m=read(w/REVIEW);verify_meta(c,m);approval(c,m,w/PLAN);check(baseline(r,c,w,'baseline-apply.private.json')==m['baseline_state_sha256'],'Durable empty state changed since reviewed plan')
    check(exists(r,c,'payload',guest.payload_name(guest_config(c,m['payload_sha256']))),'Approved exact payload missing')
    init(r,c,w,m);validate_plan.validate(json.loads(tf(r,c,w,m,'show','-json',str(w/PLAN))),c,m['cloud_init_sha256'])
    # Marker only after all gates, before possible partial apply. Cleanup checks this.
    write(w/'apply-started.json',{'plan_sha256':m['plan_sha256'],'scope_sha256':m['scope_sha256']});tf(r,c,w,m,'apply','-input=false',str(w/PLAN))
    rows=r.azj('resource','list','--resource-group',s.TARGET,'--subscription',c['subscription'])
    check(all(x['id'].lower() in allowed_ids(c['subscription']) for x in rows),'Unexpected deployed resource')
    vm=r.azj('vm','show','--resource-group',s.TARGET,'--name',s.TARGET,'--subscription',c['subscription'])
    guest_id=guard(c)+f'/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{s.GUEST}'
    check(vm['hardwareProfile']['vmSize']=='Standard_D16as_v5' and vm['storageProfile']['osDisk']['diskSizeGb']==150 and vm['identity']['type']=='UserAssigned' and {x.lower() for x in vm['identity']['userAssignedIdentities']}=={guest_id.lower()},'Actual deployed VM profile drift')
    nsg=r.azj('network','nsg','show','--resource-group',s.TARGET,'--name',s.TARGET+'-nsg','--subscription',c['subscription'])
    rules=nsg['securityRules'];check(len(rules)==1 and rules[0]['access']=='Deny' and rules[0]['direction']=='Inbound' and rules[0]['sourceAddressPrefix']=='*' and rules[0]['destinationPortRange']=='*','Actual inbound deny drift')
    print('Approved saved plan applied; real deployed compute/guest identity/deny-all inbound verified. Application acceptance pending.')


def evidence_ok(data,receipt,c,m):
    check(set(receipt)=={'source_commit','payload_sha256','result','evidence_sha256','evidence_bytes'} and receipt['source_commit']==c['source_commit'] and receipt['payload_sha256']==m['payload_sha256'] and receipt['result'] in ('PASS','FAIL') and receipt['evidence_bytes']==len(data) and 0<len(data)<=guest.MAX_EVIDENCE and receipt['evidence_sha256']==sha(data),'Exact guest evidence receipt mismatch')
    return receipt['result']=='PASS'

def inspect_evidence(path,receipt,expected_product_sha=None):
    return _annual.verify_archive(path,'azure',expected_product_sha,receipt['source_commit'],receipt['result']=='PASS')

def poll(r,c,w,seconds=1500):
    check_login(r,c);m=read(w/REVIEW);verify_meta(c,m);prefix=c['source_commit']+'-'+m['payload_sha256'];ready=w/'evidence-ready.json'
    if ready.exists():
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write('ready=true\n')
        return
    deadline=min(at(c['work_deadline']),now()+dt.timedelta(seconds=seconds))
    while now()<deadline:
        if exists(r,c,'evidence','receipt-'+prefix+'.json'):
            dest=w/'guest';dest.mkdir(mode=0o700);download(r,c,'evidence','receipt-'+prefix+'.json',dest/'receipt.json');receipt=read(dest/'receipt.json');download(r,c,'evidence','evidence-'+prefix+'.tar.gz',dest/'evidence.tar.gz');evidence_ok((dest/'evidence.tar.gz').read_bytes(),receipt,c,m);expected=read(SHARED/'source-refs.json')['product']['commit'];check(expected==c['approved_product_commit'],'Approved product commit mismatch');passed=inspect_evidence(dest/'evidence.tar.gz',receipt,expected);write(ready,{'passed':passed,'receipt_sha256':sha((dest/'receipt.json').read_bytes())});print('Actual private guest evidence verified:', 'PASS' if passed else 'FAIL');
            with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write('ready=true\n')
            return
        time.sleep(20)
    print('Evidence still pending after bounded poll; no green claim.')
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write('ready=false\n')

def result(w):check((w/'evidence-ready.json').is_file() and read(w/'evidence-ready.json')['passed'] is True,'End-to-end acceptance failed or no actual guest evidence; red')

def destroy_check(plan,c):
    check(plan.get('errored') is False,'Errored destroy plan')
    rows=plan.get('resource_changes',[])
    check(isinstance(rows,list) and len({row['address'] for row in rows})==len(rows),'Invalid destroy plan resources')
    deleting=False
    for row in rows:
        change=row['change'];actions=change['actions']
        if row['mode']=='data':check(row['address']=='data.azurerm_resource_group.runner' and actions in (['read'],['no-op']),'Unexpected data source on cleanup');continue
        check(row['mode']=='managed' and row['address'] in validate_plan.WANTED and row['type']==validate_plan.WANTED[row['address']] and actions in (['delete'],['no-op']),'Unexpected cleanup plan change')
        before=change.get('before') or {}
        if actions==['no-op']:
            check(not before and change.get('after') is None,'Destroy plan retains managed resource')
            continue
        deleting=True
        check(change.get('after') is None and before.get('resource_group_name',s.TARGET)==s.TARGET and before.get('location',s.REGION)==s.REGION,'Cleanup outside approved group')
        if before.get('id'):check(before['id'].lower() in allowed_ids(c['subscription']),'Cleanup ID outside exact approved group')
        if before.get('tags'):check(before['tags'].get('run_id')=='code647' and before['tags'].get('expires_at')==c['expires_at'],'Cleanup tags mismatch')
    check(not deleting or plan.get('applyable') is True,'Destroy changes not applyable')
    return deleting

def cleanup(r,c,w):
    if not (w/'apply-started.json').exists():print('No approved apply attempted; no cleanup mutation.');return
    check_login(r,c);m=read(w/REVIEW);approval(c,m,w/PLAN);check(read(w/'apply-started.json')=={'plan_sha256':m['plan_sha256'],'scope_sha256':m['scope_sha256']},'Cleanup marker mismatch')
    if r.azj('group','exists','--name',s.TARGET,'--subscription',c['subscription']) is False:
        print('Target group already absent according to actual Azure readback.');return
    rows=r.azj('resource','list','--resource-group',s.TARGET,'--subscription',c['subscription']);check(all(x['id'].lower() in allowed_ids(c['subscription']) for x in rows),'Unexpected actual target resource during cleanup')
    if exists(r,c,'state',STATE):
        target=w/'destroy.tfplan';tf(r,c,w,m,'plan','-destroy','-input=false','-out='+str(target))
        if destroy_check(json.loads(tf(r,c,w,m,'show','-json',str(target))),c):tf(r,c,w,m,'apply','-input=false',str(target))
    check(r.azj('resource','list','--resource-group',s.TARGET,'--subscription',c['subscription'])==[],'Actual target assets remain; independent TTL cleanup still armed')
    print('Actual target group inventory empty; separate controller removes exact group. Guard retirement/billing still required.')


def main():
    p=argparse.ArgumentParser();p.add_argument('phase',choices=['context','plan','apply','poll','result','cleanup']);a=p.parse_args()
    try:
        os.umask(0o077);c=config();
        if a.phase=='context':verify_source_context(c)
        verify_context(c);w=workdir();r=Runner()
        if a.phase=='context':return 0
        if a.phase=='result':result(w)
        else:globals()[a.phase](r,c,w)
        return 0
    except Exception:
        print('PROOF_BLOCKED: exact context/config/phase validation or provider operation failed; private details omitted.',file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
