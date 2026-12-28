"""One-time owner-admin code bootstrap (default preview). No manual payload upload.
Only execute following actual measured OIDC claims, explicit owner scope approval,
review of generated role manifest, current cost/quota and exact protection proof.
This is an unexecuted candidate; no live resources created by author.
"""
import argparse,datetime as dt,json,os,pathlib,sys,time,uuid
import pipeline as p
import scope_contract as s
import owner_bootstrap_plan as bootstrap_plan

def setup(r,c,out,approval):
    model= bootstrap_plan.model(c);h=p.sha(p.canonical(model));p.check(approval=='APPROVED CONTROL ONLY '+h,'Exact separate owner control approval absent')
    identity=r.azj('account','show');p.check(identity['id'].lower()==c['subscription'] and identity['tenantId'].lower()==c['tenant_id'] and identity['user']['type']=='user' and identity['state']=='Enabled','Wrong owner subscription')
    p.check(c['owner_no_admin_bypass_verified'] is True and c['fresh_price_evidence_usd']>0 and c['fresh_price_evidence_usd']<=c['ceiling_usd']<=5 and 0<=(p.now()-p.at(c['pricing_checked_at'])).total_seconds()<=86400,'Unapproved price/protection')
    p.check((p.at(c['work_deadline'])-p.now()).total_seconds()>=5400 and (p.at(c['expires_at'])-p.now()).total_seconds()<=10800,'Insufficient exact lease for controls')
    sub=c['subscription'];region=c['region']
    for name in (s.TARGET,s.GUARD):p.check(r.azj('group','exists','--name',name,'--subscription',sub) is False,'Exact group collision; no reuse')
    p.check(r.azj('storage','account','check-name','--name',c['storage_account'])['nameAvailable'] is True,'Exact account unavailable')
    for ns in ('Microsoft.ManagedIdentity','Microsoft.Automation','Microsoft.Compute','Microsoft.Network','Microsoft.DevTestLab','Microsoft.Storage'):
        p.check(r.azj('provider','show','--namespace',ns,'--subscription',sub)['registrationState']=='Registered','Provider not registered; owner must separately approve exact registration')
    for role in model['roles'].values():p.check(r.azj('role','definition','list','--name',role['Name'],'--subscription',sub)==[],'Role name collision')
    sku=r.azj('vm','list-skus','--location',region,'--size','Standard_D16as_v5','--all','--subscription',sub)
    candidates=[x for x in sku if x['name']=='Standard_D16as_v5' and x['resourceType']=='virtualMachines']
    p.check(len(candidates)==1 and candidates[0]['restrictions']==[],'SKU restricted/unavailable')
    quotas=r.azj('vm','list-usage','--location',region,'--subscription',sub)
    headroom={x['name']['value'].lower():int(x['limit'])-int(x['currentValue']) for x in quotas}
    p.check(headroom.get('cores',0)>=16 and headroom.get('standarddasv5family',0)>=16,'Insufficient actual regional/family vCPU quota')
    image=r.azj('vm','image','show','--location',region,'--urn','Canonical:ubuntu-24_04-lts:server:'+c['image_version'],'--subscription',sub)
    p.check(image['name']==c['image_version'],'Exact Marketplace image unavailable')
    baseline_rows=r.azj('resource','list','--subscription',sub)
    from owner_retire import inventory
    baseline_file=out/'subscription-before.private.json';p.write(baseline_file,{'resource_ids':sorted(inventory(baseline_rows))})
    c['subscription_inventory_before_sha256']=p.sha(baseline_file.read_bytes())
    tags=['project=rag-modulo','purpose=ephemeral-code-proof','run_id=code647','expires_at='+c['expires_at']]
    for name in (s.TARGET,s.GUARD):r.az('group','create','--name',name,'--location',region,'--subscription',sub,'--tags',*tags)
    r.az('storage','account','create','--name',c['storage_account'],'--resource-group',s.GUARD,'--subscription',sub,'--location',region,'--sku','Standard_LRS','--kind','StorageV2','--allow-blob-public-access','false','--allow-shared-key-access','false','--https-only','true','--min-tls-version','TLS1_2','--public-network-access','Enabled','--default-action','Allow','--encryption-services','blob','--tags',*tags)
    for name in s.CONTAINERS.values():
        url='https://management.azure.com'+p.storage(c)+'/blobServices/default/containers/'+name+'?api-version=2023-05-01'
        r.az('rest','--method','put','--url',url,'--body','{"properties":{"publicAccess":"None"}}')
    p.storage_private(r,c)
    ids={}
    for name in (s.DEPLOY,s.GUEST):
        r.az('identity','create','--name',name,'--resource-group',s.GUARD,'--location',region,'--subscription',sub,'--tags',*tags)
        ids[name]=r.azj('identity','show','--name',name,'--resource-group',s.GUARD,'--subscription',sub)
    r.az('identity','federated-credential','create','--name','protected-code-proof-only','--identity-name',s.DEPLOY,'--resource-group',s.GUARD,'--subscription',sub,'--issuer','https://token.actions.githubusercontent.com','--subject',c['measured_subject'],'--audiences','api://AzureADTokenExchange')
    def fed(name):return r.azj('identity','federated-credential','list','--identity-name',name,'--resource-group',s.GUARD,'--subscription',sub)
    f=fed(s.DEPLOY);p.check(len(f)==1 and f[0]['subject']==c['measured_subject'] and f[0]['issuer']=='https://token.actions.githubusercontent.com' and f[0]['audiences']==['api://AzureADTokenExchange'] and fed(s.GUEST)==[],'Unexpected actual identity trust')
    prefix=p.auto(c)
    def rest(method,tail='',body=None,file=None):
        args=['rest','--method',method,'--url','https://management.azure.com'+prefix+tail+'?api-version='+p.AUTO]
        if body is not None:args+=['--body',json.dumps(body,separators=(',',':'))]
        if file is not None:args+=['--headers','Content-Type=text/plain','--body','@'+str(file)]
        return r.az(*args)
    rest('put',body={'location':region,'identity':{'type':'SystemAssigned'},'tags':dict(x.split('=',1) for x in tags),'properties':{'sku':{'name':'Basic'},'publicNetworkAccess':True}})
    cp=json.loads(rest('get'))['identity']['principalId'];dp=ids[s.DEPLOY]['principalId'];gp=ids[s.GUEST]['principalId']
    p.check(len({cp.lower(),dp.lower(),gp.lower()})==3,'Identity separation failed')
    principal={s.DEPLOY:dp,s.GUEST:gp,s.CLEANUP:cp}
    optional=c.get('evidence_reader_principal_id')
    if optional is not None:p.check(optional.lower() not in {dp.lower(),gp.lower(),cp.lower()},'Evidence reader must be separate');principal['OPTIONAL_EVIDENCE_READER']=optional
    for key,role in model['roles'].items():
        f=out/(key+'.json');p.write(f,role);r.az('role','definition','create','--role-definition',str(f));entry=model['entries'][key]
        r.az('role','assignment','create','--assignee-object-id',principal[entry['principal']],'--assignee-principal-type',c['evidence_reader_principal_type'] if entry['principal']=='OPTIONAL_EVIDENCE_READER' else 'ServicePrincipal','--role',role['Name'],'--scope',entry['scope'])
    # Actual owner readback must exactly equal generated role names/definitions/assignments.
    seen={}
    for name,pid in principal.items():
        expected={(model['roles'][k]['Name'],v['scope'].lower()) for k,v in model['entries'].items() if v['principal']==name}
        rows=r.azj('role','assignment','list','--assignee',pid,'--all','--subscription',sub);observed={(x['roleDefinitionName'],x['scope'].lower()) for x in rows if x['principalId'].lower()==pid.lower()};p.check(expected<=observed if name=='OPTIONAL_EVIDENCE_READER' else observed==expected,'Actual role assignment drift');seen[name]=sorted(expected if name=='OPTIONAL_EVIDENCE_READER' else observed)
    for key,role in model['roles'].items():
        rows=r.azj('role','definition','list','--name',role['Name'],'--subscription',sub);p.check(len(rows)==1,'Role definition absent');row=rows[0]
        p.check({x.lower() for x in row['assignableScopes']}=={x.lower() for x in role['AssignableScopes']} and len(row['permissions'])==1,'Actual role assignable scope drift')
        for a,b in [('actions','Actions'),('notActions','NotActions'),('dataActions','DataActions'),('notDataActions','NotDataActions')]:p.check({x.lower() for x in row['permissions'][0].get(a,[])}=={x.lower() for x in role[b]},'Actual role semantics drift')
    for mode in ('preflight','cleanup'):
        f=out/(mode+'.py');f.write_text(p.runbook(c,mode));path='/runbooks/expiry-'+mode
        rest('put',path,{'location':region,'properties':{'runbookType':'Python3','logProgress':False,'logVerbose':False,'description':'Exact codeproof TTL '+mode}});rest('put',path+'/draft/content',file=f);rest('post',path+'/publish')
    for name,when in p.schedules(c).items():
        rest('put','/schedules/'+name,{'properties':{'description':'Exact proof RG expiry','startTime':when.isoformat(),'frequency':'OneTime','timeZone':'UTC','interval':1}})
        rest('put','/jobSchedules/'+str(uuid.uuid4()),{'properties':{'schedule':{'name':name},'runbook':{'name':'expiry-cleanup'},'parameters':{}}})
    job=str(uuid.uuid4());rest('put','/jobs/'+job,{'properties':{'runbook':{'name':'expiry-preflight'},'parameters':{}}})
    for _ in range(60):
        status=json.loads(rest('get','/jobs/'+job))['properties']['status']
        if status=='Completed':break
        p.check(status not in ('Failed','Stopped','Suspended'),'Actual independent preflight failed');time.sleep(5)
    else:raise ValueError('Independent preflight did not complete')
    c.update(deploy_client_id=ids[s.DEPLOY]['clientId'].lower(),guest_client_id=ids[s.GUEST]['clientId'].lower(),deploy_principal_id=dp.lower(),guest_principal_id=gp.lower(),cleanup_principal_id=cp.lower(),controller_job_id=job.lower(),quota_checked_at=p.now().strftime('%Y-%m-%dT%H:%M:%SZ'),available_vcpus=min(headroom['cores'],headroom['standarddasv5family']),sku_restrictions=[],owner_role_receipt_sha256=p.sha(p.canonical({'assignments':seen,'roles':model['roles']})))
    p.actual_controller(r,c);p.empty_group(r,c);p.write(out/'owner-config.private.json',c)
    print('Actual separate identities, private storage, exact role and controller readback verified; NO VM created. Private owner config ready; only noncredential metadata goes into protected GitHub config.');print('Owner config SHA256:',p.sha(p.canonical(c)))

def main():
    a=argparse.ArgumentParser();a.add_argument('--config',required=True);a.add_argument('--out',required=True);a.add_argument('--execute-owner-approved-control',action='store_true');x=a.parse_args();os.umask(0o077)
    try:
        c=p.read(x.config);model= bootstrap_plan.model(c);digest=p.sha(p.canonical(model));print('Exact proposed control scope SHA256:',digest)
        if not x.execute_owner_approved_control:
            print('PREVIEW ONLY: no provider calls. Review exact roles before separate owner approval.');return 0
        out=pathlib.Path(x.out);out.mkdir(mode=0o700);setup(p.Runner(),c,out,os.environ.get('OWNER_CONTROL_APPROVAL',''));return 0
    except (ValueError,AssertionError,KeyError,OSError,TypeError):print('OWNER CONTROL BLOCKED: private details omitted. Do not retry mutations blindly.',file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
