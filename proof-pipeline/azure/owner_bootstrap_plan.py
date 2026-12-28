"""Owner-only *offline* bootstrap specification generator. No calls or mutations.
Actual owner CloudShell code setup follows OWNER-BOOTSTRAP.md; no owner Blob role.
"""
import argparse,hashlib,json,pathlib,re
import scope_contract as s
import pipeline as p

GUARD_READ=['Microsoft.Automation/automationAccounts/read','Microsoft.Automation/automationAccounts/schedules/read','Microsoft.Automation/automationAccounts/jobSchedules/read','Microsoft.Automation/automationAccounts/jobs/read','Microsoft.Automation/automationAccounts/jobs/output/read','Microsoft.Automation/automationAccounts/runbooks/read','Microsoft.Automation/automationAccounts/runbooks/content/read']

def model(c):
    p.check(s.UUID.fullmatch(c['subscription']) and s.HEX40.fullmatch(c['source_commit']) and s.HEX64.fullmatch(c['security_review_sha256']),"Invalid exact owner control IDs")
    p.check(c['source_classification'] in ('PUBLIC_REVIEWED_SOURCE','PRIVATE_REVIEWED_SOURCE') and c['owner_no_admin_bypass_verified'] is True,'Unreviewed security/protection scope')
    p.check(c['target']==s.TARGET and c['guard']==s.GUARD and c['region']==s.REGION,'Wrong root scope')
    p.check(c['source_classification']==('PRIVATE_REVIEWED_SOURCE' if c['repository_private'] else 'PUBLIC_REVIEWED_SOURCE') and (c['repository_private']!=(c['repository']==c['public_source_repository'])),'Wrong reviewed repo classification')
    p.check(c['measured_subject'] in {f"repo:{c['repository']}:environment:{c['environment']}",f"repo:{c['repository'].split('/')[0]}@{c['owner_id']}/{c['repository'].split('/')[1]}@{c['repository_id']}:environment:{c['environment']}"},'Exact measured subject required')
    exact=json.loads((p.ROOT/'deploy-role-actions.json').read_text());entries=s.grants(c['subscription'],c['storage_account'])
    entries.update(deploy_target={'principal':s.DEPLOY,'scope':p.scope(c),'actions':exact['deploy_actions'],'data_actions':[]},cleanup_target={'principal':s.CLEANUP,'scope':p.scope(c),'actions':exact['cleanup_actions'],'data_actions':[]},deploy_guard={'principal':s.DEPLOY,'scope':p.auto(c),'actions':GUARD_READ,'data_actions':[]},deploy_state={'principal':s.DEPLOY,'scope':p.storage(c)+'/blobServices/default/containers/'+s.CONTAINERS['state'],'actions':[],'data_actions':['Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read','Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write','Microsoft.Storage/storageAccounts/blobServices/containers/blobs/delete']})
    if c.get('evidence_reader_principal_id') is not None:
        p.check(s.UUID.fullmatch(c['evidence_reader_principal_id']) and c['evidence_reader_principal_type'] in ('User','ServicePrincipal'),'Exact optional read-only identity required')
        entries['optional_evidence_reader']={'principal':'OPTIONAL_EVIDENCE_READER','scope':p.storage(c)+'/blobServices/default/containers/'+s.CONTAINERS['evidence'],'actions':['Microsoft.Storage/storageAccounts/blobServices/containers/read'],'data_actions':[s.READ]}
    roles={}
    for key,item in entries.items():
        # AssignableScopes must be RG or subscription. Actual assignment uses exact
        # resource/container scope, independent of role definition's assignability.
        assignable=p.scope(c) if item['scope'].lower().startswith(p.scope(c).lower()) else p.guard(c)
        roles[key]={'Name':'RAG-Code647-'+key,'IsCustom':True,'Description':'Exact ephemeral proof only','Actions':item['actions'],'NotActions':[],'DataActions':item['data_actions'],'NotDataActions':[],'AssignableScopes':[assignable]}
    control_keys=('repository','repository_id','owner_id','repository_private','public_source_repository','ref','environment','source_commit','source_classification','approved_product_commit','security_review_sha256','owner_no_admin_bypass_verified','measured_subject','subscription','tenant_id','storage_account','target','guard','region','guest_identity_name','vm_size','disk_gib','image_version','expires_at','work_deadline','cleanup_at','fresh_price_evidence_usd','ceiling_usd','pricing_checked_at','evidence_reader_principal_id','evidence_reader_principal_type')
    return {'approved_control_config':{k:c[k] for k in control_keys},'entries':entries,'roles':roles,'runbook_hashes':{mode:p.sha(p.runbook(c,mode).encode()) for mode in ('preflight','cleanup')},'schedule_utc':{name:t.strftime('%Y-%m-%dT%H:%M:%SZ') for name,t in p.schedules(c).items()},'budget_ceiling_usd':5,'no_owner_data_plane_role':True}

def main():
    a=argparse.ArgumentParser();a.add_argument('--config',required=True);a.add_argument('--out',required=True);x=a.parse_args();c=json.loads(pathlib.Path(x.config).read_text());o=pathlib.Path(x.out);o.mkdir(mode=0o700)
    m=model(c);(o/'bootstrap-specification.json').write_text(json.dumps(m,indent=2,sort_keys=True));
    for k,v in m['roles'].items():(o/(k+'.json')).write_text(json.dumps(v,indent=2,sort_keys=True))
    for mode in ('preflight','cleanup'):(o/(mode+'.py')).write_text(p.runbook(c,mode))
    print('Offline exact owner bootstrap specification SHA256:',p.sha(p.canonical(m)));print('No Azure or GitHub actions taken.')
if __name__=='__main__':main()
