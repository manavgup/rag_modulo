"""Offline exact-scope contract for proposed private-repository code-only proof."""
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

REGION='canadacentral'
DEPLOY='rag-deploy-code647'
GUEST='rag-guest-code647'
CLEANUP='rag-expiry-code647'
TARGET='rag-ephemeral-code647'
GUARD='rag-guard-code647'
CONTAINERS={'state':'ragproof-state','payload':'ragproof-payload','evidence':'ragproof-evidence'}
READ='Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read'
WRITE='Microsoft.Storage/storageAccounts/blobServices/containers/blobs/write'
ASSIGN='Microsoft.ManagedIdentity/userAssignedIdentities/assign/action'
IDENTITY_READ='Microsoft.ManagedIdentity/userAssignedIdentities/read'
UUID=re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
HEX40=re.compile('[0-9a-f]{40}')
HEX64=re.compile('[0-9a-f]{64}')

def check(ok,message):
    if not ok:raise ValueError(message)

def sha(obj):return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def scope(config,now):
    check(type(config.get('repository_private')) is bool and config.get('source_classification') in {'PUBLIC_REVIEWED_SOURCE','PRIVATE_REVIEWED_SOURCE'},'Approved source classification required')
    check(config['repository_private']==(config['source_classification']=='PRIVATE_REVIEWED_SOURCE') and HEX40.fullmatch(config['approved_product_commit']) and HEX64.fullmatch(config['security_review_sha256']),'Approved security-review evidence/source mismatch')
    check(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',config['repository']) and (config['repository_private'] != (config['repository']==config.get('public_source_repository'))),'Exact approved source repository required')
    check(str(config['repository_id']).isdigit() and str(config['owner_id']).isdigit(),'Verified immutable repository IDs required')
    check(config['ref']=='refs/heads/proof/code-only-azure-647' and config['environment']=='rag-cloud-codeonly-azure-647','Unexpected protected proof context')
    check(config['source_commit'] and HEX40.fullmatch(config['source_commit']) and HEX64.fullmatch(config['payload_sha256']),'Exact source and generated payload identity required')
    check(UUID.fullmatch(config['subscription']) and UUID.fullmatch(config['guest_client_id']) and config['vm_size']=='Standard_D16as_v5' and config['disk_gib']==150 and config['region']==REGION,'VM or subscription mismatch')
    check(config['target']==TARGET and config['guard']==GUARD and config['guest_identity_name']==GUEST,'Proof scope mismatch')
    check(config['app_ingress']==[] and config['ssh_ingress']==[] and config['static_cloud_credentials'] is False,'No inbound or static credentials')
    end=dt.datetime.fromisoformat(config['expires_at']);work=dt.datetime.fromisoformat(config['work_deadline'])
    check(0<(work-now).total_seconds()<=9000 and (end-work).total_seconds()==1800 and (end-now).total_seconds()<=10800,'Invalid lease')
    check(0<config['fresh_price_evidence_usd']<=config['ceiling_usd']<=5,'Budget exceeds ceiling')
    check(0<=(now-dt.datetime.fromisoformat(config['pricing_checked_at'])).total_seconds()<=86400,'Stale price evidence')
    return sha(config)

def grants(sub,storage):
    check(UUID.fullmatch(sub) and re.fullmatch(r'ragproof[a-f0-9]{14}',storage),'Unexpected scope identifiers')
    guard=f'/subscriptions/{sub}/resourceGroups/{GUARD}'
    guest=guard+f'/providers/Microsoft.ManagedIdentity/userAssignedIdentities/{GUEST}'
    account=guard+f'/providers/Microsoft.Storage/storageAccounts/{storage}/blobServices/default/containers/'
    # The frozen original deploy and cleanup roles remain scoped to exact RGs; these are only NEW scopes.
    account_scope=guard+f'/providers/Microsoft.Storage/storageAccounts/{storage}'
    return {'deploy_storage_metadata':{'principal':DEPLOY,'scope':account_scope,'actions':['Microsoft.Storage/storageAccounts/read','Microsoft.Storage/storageAccounts/blobServices/containers/read'],'data_actions':[]},
      'deploy_assign':{'principal':DEPLOY,'scope':guest,'actions':[IDENTITY_READ,ASSIGN],'data_actions':[]},
      'deploy_payload':{'principal':DEPLOY,'scope':account+CONTAINERS['payload'],'actions':[],'data_actions':[READ,WRITE]},
      'deploy_evidence':{'principal':DEPLOY,'scope':account+CONTAINERS['evidence'],'actions':[],'data_actions':[READ]},
      'guest_payload':{'principal':GUEST,'scope':account+CONTAINERS['payload'],'actions':[],'data_actions':[READ]},
      'guest_evidence':{'principal':GUEST,'scope':account+CONTAINERS['evidence'],'actions':[],'data_actions':[WRITE]}}

def verify_context(context,config,actual_repo,measured_subject):
    check(actual_repo['private'] is config['repository_private'] and actual_repo['id']==int(config['repository_id']) and actual_repo['full_name']==config['repository'] and str(actual_repo['owner']['id'])==config['owner_id'],'Actual repository identity/visibility mismatch')
    check(context=={'repository':config['repository'],'repository_id':config['repository_id'],'repository_owner_id':config['owner_id'],'ref':config['ref'],'event_name':'push','run_attempt':'1','sha':config['source_commit'],'workflow_sha':config['source_commit'],'environment':config['environment'],'sub':measured_subject,'iss':'https://token.actions.githubusercontent.com','aud':'api://AzureADTokenExchange'},'Unexpected protected workflow context')
    allowed={f"repo:{config['repository']}:environment:{config['environment']}",f"repo:{config['repository'].split('/')[0]}@{config['owner_id']}/{config['repository'].split('/')[1]}@{config['repository_id']}:environment:{config['environment']}"}
    check(measured_subject in allowed,'Unmeasured or wildcard subject')

def verify_approval(saved_plan,expected_sha,scope_digest,approved):
    check(HEX64.fullmatch(expected_sha) and hashlib.sha256(saved_plan).hexdigest()==expected_sha,'Different or absent plan hash')
    check(approved=={'plan_sha256':expected_sha,'scope_sha256':scope_digest,'decision':'OWNER_APPROVED_EXACT_PLAN'},'No exact plan authorization')
