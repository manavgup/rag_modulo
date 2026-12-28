"""Owner-only final control retirement. Default preview; no provider calls.
Run only after independently verified target absence and private evidence preserved.
"""
import argparse,json,os,pathlib,stat,sys,time
import pipeline as p
import scope_contract as s
import owner_bootstrap_plan as bp


def inventory(rows):
    p.check(isinstance(rows,list) and all(isinstance(x.get('id'),str) for x in rows),'Complete inventory not verified')
    ids=[x['id'].lower() for x in rows];p.check(len(ids)==len(set(ids)),'Duplicate Azure resource inventory');return set(ids)


def guard_inventory(r,c,checkpoint_ids=None):
    """Azure lists two exact runbook child resources; child tags need not be inherited."""
    sub=c['subscription'];parent=p.auto(c)
    top={p.storage(c).lower(),parent.lower()}|{(p.guard(c)+f'/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{name}').lower() for name in (s.DEPLOY,s.GUEST)}
    children={(parent+'/runbooks/expiry-'+mode).lower() for mode in ('preflight','cleanup')}
    rows=r.azj('resource','list','--resource-group',s.GUARD,'--subscription',sub);actual=inventory(rows)
    if checkpoint_ids is None:
        p.check(top<=actual<=top|children,'Unexpected/missing guard resources; no bulk deletion')
    else:
        p.check(actual<=set(checkpoint_ids)<=top|children,'Unexpected guard inventory on resume; no bulk deletion')
    for row in rows:
        if row['id'].lower() in top:p.check(row.get('tags',{}).get('run_id')=='code647' and row['tags'].get('expires_at')==c['expires_at'],'Top-level guard tags drift')
    # Verify actual published children through exact parent URLs even when resource list omits nested objects.
    modes=('preflight','cleanup')
    if checkpoint_ids is not None:
        if parent.lower() not in actual:
            p.check(not (actual&children),'Orphaned runbook inventory; no bulk deletion')
            modes=()
        else:
            live=r.azj('rest','--method','get','--url','https://management.azure.com'+parent+'/runbooks?api-version='+p.AUTO)
            p.check(not live.get('nextLink') and isinstance(live.get('value'),list),'Incomplete resumed runbook inventory')
            child_ids={row['id'].lower() for row in live['value']}
            p.check(child_ids<=children and len(child_ids)==len(live['value']),'Unexpected resumed runbook child')
            modes=tuple(mode for mode in modes if (parent+'/runbooks/expiry-'+mode).lower() in child_ids)
    for mode in modes:
        child=parent+'/runbooks/expiry-'+mode;url='https://management.azure.com'+child
        info=r.azj('rest','--method','get','--url',url+'?api-version='+p.AUTO)
        p.check(info['id'].lower()==child.lower() and info['properties']['state']=='Published','Exact published expiry child identity mismatch')
        content=r.az('rest','--method','get','--url',url+'/content?api-version='+p.AUTO)
        try:
            decoded=json.loads(content)
            if isinstance(decoded,str):content=decoded
        except ValueError:pass
        p.check(p.sha(content.encode())==p.sha(p.runbook(c,mode).encode()),'Exact published expiry runbook content drift')
    return actual


def role_snapshot(r,c,checkpoint_roles=None):
    model=bp.model(c);ids={s.DEPLOY:c['deploy_principal_id'],s.GUEST:c['guest_principal_id'],s.CLEANUP:c['cleanup_principal_id'],'OPTIONAL_EVIDENCE_READER':c.get('evidence_reader_principal_id')};sub=c['subscription'];snapshot=[]
    # Prevalidate all definitions and assignments before making any mutations.
    for key,role in model['roles'].items():
        actual=r.azj('role','definition','list','--name',role['Name'],'--subscription',sub);p.check(isinstance(actual,list) and len(actual)<=1,'Unexpected role definition count')
        if not actual:
            p.check(checkpoint_roles is not None and role['Name'] in checkpoint_roles,'Exact role definition missing before verified checkpoint')
            role_id=checkpoint_roles[role['Name']]
            assignments=r.azj('role','assignment','list','--all','--subscription',sub)
            p.check(isinstance(assignments,list) and all(not x['roleDefinitionId'].lower().endswith('/'+role_id.lower()) for x in assignments),'Assignments remain for previously removed role')
            continue
        definition=actual[0];perms=definition['permissions'];p.check(definition['roleName']==role['Name'] and len(perms)==1 and {x.lower() for x in definition['assignableScopes']}=={x.lower() for x in role['AssignableScopes']},'Role definition scope changed')
        for a,b in [('actions','Actions'),('notActions','NotActions'),('dataActions','DataActions'),('notDataActions','NotDataActions')]:p.check({x.lower() for x in perms[0].get(a,[])}=={x.lower() for x in role[b]},'Role permission changed')
        role_id=definition['id'].split('/')[-1];p.check(s.UUID.fullmatch(role_id.lower()) is not None,'Exact role definition ID missing')
        p.check(checkpoint_roles is None or checkpoint_roles.get(role['Name'])==role_id,'Role definition ID drift since verified checkpoint')
        item=model['entries'][key];principal=ids[item['principal']]
        assignments=r.azj('role','assignment','list','--role',role_id,'--all','--subscription',sub)
        p.check(isinstance(assignments,list) and all(x['scope'].lower()==item['scope'].lower() and x['principalId'].lower()==principal.lower() and x['roleDefinitionId'].lower().endswith('/'+role_id.lower()) for x in assignments),'Unexpected role assignment outside exact proof; owner review')
        snapshot.append((role['Name'],role_id,assignments))
    return snapshot


def absent(r,sub,name,sleep):
    for _ in range(12):
        found=r.azj('role','definition','list','--name',name,'--subscription',sub);p.check(isinstance(found,list),'Role absence not verified')
        if not found:return
        sleep(5)
    raise ValueError('Temporary role definition still present')


def retire(r,c,approved,evidence,baseline_path,*,sleep=time.sleep):
    digest=p.sha(p.canonical(c));p.check(evidence in ('EVIDENCE_EXPORTED','OWNER_VERIFIED_NO_EVIDENCE_AVAILABLE') and approved=='APPROVED RETIRE '+digest+' '+evidence,'Exact owner retirement/evidence approval absent')
    baseline_path=pathlib.Path(baseline_path);baseline_bytes=baseline_path.read_bytes()
    p.check(p.sha(baseline_bytes)==c['subscription_inventory_before_sha256'],'Owner-captured pre-bootstrap inventory digest mismatch')
    baseline=json.loads(baseline_bytes);p.check(set(baseline)=={'resource_ids'} and len(baseline['resource_ids'])==len(set(baseline['resource_ids'])),'Malformed baseline inventory');before=set(baseline['resource_ids'])
    account=r.azj('account','show');p.check(account['id'].lower()==c['subscription'] and account['user']['type']=='user','Wrong owner subscription')
    sub=c['subscription'];p.check(r.azj('group','exists','--name',s.TARGET,'--subscription',sub) is False,'Target RG still present; independent cleanup must finish first')
    checkpoint_path=baseline_path.parent/'retire-checkpoint.private.json'
    names={role['Name'] for role in bp.model(c)['roles'].values()}
    checkpoint=None
    if checkpoint_path.exists():
        st=checkpoint_path.lstat();p.check(stat.S_ISREG(st.st_mode) and st.st_uid==os.getuid() and stat.S_IMODE(st.st_mode)==0o600,'Private retirement checkpoint required')
        checkpoint=p.read(checkpoint_path)
        p.check(set(checkpoint)=={'scope_sha256','baseline_sha256','guard_ids','role_ids'} and checkpoint['scope_sha256']==digest and checkpoint['baseline_sha256']==c['subscription_inventory_before_sha256'] and set(checkpoint['role_ids'])==names and all(s.UUID.fullmatch(x) for x in checkpoint['role_ids'].values()),'Retirement checkpoint scope/role IDs invalid')
    guard_exists=r.azj('group','exists','--name',s.GUARD,'--subscription',sub)
    p.check(type(guard_exists) is bool,'Guard group existence not verified')
    if not guard_exists:
        # On a repeated completed teardown, check absence independently. A
        # checkpoint is required to interpret missing IDs as a previous run.
        p.check(checkpoint is not None,'Guard already absent but no verified retirement checkpoint; review exact residuals')
        p.check(not role_snapshot(r,c,checkpoint['role_ids']),'Residual role after guard deletion; owner review')
        final=inventory(r.azj('resource','list','--subscription',sub))
        p.check(final==before and not final.intersection(checkpoint['guard_ids']),'Final subscription inventory changed; no unrelated resource removed')
        print('Already retired: actual exact target, guard, temporary roles and assignments absent; no mutations.')
        return
    actual=guard_inventory(r,c,None if checkpoint is None else checkpoint['guard_ids'])
    roles=role_snapshot(r,c,None if checkpoint is None else checkpoint['role_ids'])
    # Record fully verified IDs before any mutation. Repeated attempts
    # revalidate live identities, scopes, permissions, assignments and tags.
    pre=inventory(r.azj('resource','list','--subscription',sub));p.check(actual<=pre,'Subscription inventory inconsistent with verified guard group')
    if checkpoint is None:
        checkpoint={'scope_sha256':digest,'baseline_sha256':c['subscription_inventory_before_sha256'],'guard_ids':sorted(actual|{(p.auto(c)+'/runbooks/expiry-'+mode).lower() for mode in ('preflight','cleanup')}),'role_ids':{name:role_id for name,role_id,_ in roles}}
        p.write(checkpoint_path,checkpoint)
    for name,role_id,assignments in roles:
        for a in assignments:r.az('role','assignment','delete','--ids',a['id'])
        for _ in range(12):
            remaining=r.azj('role','assignment','list','--role',role_id,'--all','--subscription',sub);p.check(isinstance(remaining,list),'Role assignment removal unverified')
            if not remaining:break
            sleep(5)
        else:raise ValueError('Temporary role assignment still present')
        r.az('role','definition','delete','--name',role_id,'--subscription',sub);absent(r,sub,name,sleep)
    # Recheck exact live inventory immediately before guard delete. All roles
    # must be absent, including any removed successfully on prior attempts.
    p.check(not role_snapshot(r,c,checkpoint['role_ids']),'Residual exact temporary role')
    p.check(guard_inventory(r,c,checkpoint['guard_ids'])==actual,'Guard inventory changed during role retirement')
    r.az('group','delete','--name',s.GUARD,'--subscription',sub,'--yes','--no-wait')
    for _ in range(30):
        if r.azj('group','exists','--name',s.GUARD,'--subscription',sub) is False:break
        sleep(15)
    else:raise ValueError('Guard group deletion not verified')
    p.check(r.azj('group','exists','--name',s.TARGET,'--subscription',sub) is False,'Final target group absence unverified')
    p.check(not role_snapshot(r,c,checkpoint['role_ids']),'Residual exact temporary role')
    after=inventory(r.azj('resource','list','--subscription',sub));p.check(not after.intersection(checkpoint['guard_ids']),'Residual exact guard resource')
    if after!=before or pre-actual!=before:
        delta=baseline_path.parent/'subscription-delta.private.json'
        if not delta.exists():p.write(delta,{'pre_retire_additional':sorted((pre-actual)-before),'pre_retire_missing':sorted(before-(pre-actual)),'after_additional':sorted(after-before),'after_missing':sorted(before-after)})
        raise ValueError('Unrelated subscription inventory delta; private diff saved, no unrelated resource removed')
    print('Actual exact target and guard groups absent, temporary roles/assignments absent, subscription inventory matches pre-bootstrap baseline. Billing verification remains separate.')


def main():
    a=argparse.ArgumentParser();a.add_argument('--config',required=True);a.add_argument('--evidence',choices=['EVIDENCE_EXPORTED','OWNER_VERIFIED_NO_EVIDENCE_AVAILABLE']);a.add_argument('--execute-owner-approved-retirement',action='store_true');x=a.parse_args();c=p.read(x.config);digest=p.sha(p.canonical(c));print('Exact config digest:',digest)
    if not x.execute_owner_approved_retirement:print('PREVIEW ONLY: no provider calls');return 0
    try:retire(p.Runner(),c,os.environ.get('OWNER_RETIRE_APPROVAL',''),x.evidence,pathlib.Path(x.config).parent/'subscription-before.private.json');return 0
    except (ValueError,KeyError,OSError,TypeError):print('RETIREMENT BLOCKED: exact residual scope requires review. No blind retry.',file=sys.stderr);return 1
if __name__=='__main__':raise SystemExit(main())
