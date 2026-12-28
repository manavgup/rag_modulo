"""Owner-only exact retirement, after independent target absence and private evidence export.
Dry-run by default. No new roles or data-plane grants. Refuses unexpected resources.
"""
import argparse,json,os,pathlib,tempfile
from pipeline import aws,bucket,controller_empty,config,role_readback,require,sha,PREFIX,RUN,ROLE,GUEST,FUNCTION,CONTROL,REGION,canonical
ROLES=[ROLE,GUEST,'rag-test-code647aws-expiry','rag-code647aws-cleanup','rag-code647aws-invoke']
KINDS=['deploy','guest','expiry','cleanup','invoke']
POLICIES=['deploy-network-policy','deploy-network-links-policy','deploy-compute-policy','deploy-lifecycle-policy','deploy-transport-policy']
KEYS={PREFIX+x for x in ('terraform.tfstate','terraform.tfstate.tflock','payload.tar.gz','plan.tfplan','plan-metadata.json','receipt.json','evidence.tar.gz')}

def control_presence(c):
    """Read exact dedicated names; AWS CLI automatically paginates lists."""
    def complete(command,key):
        data=aws(*command)
        require(not data.get('NextToken') and not data.get('IsTruncated') and isinstance(data.get(key),list),'Incomplete control inventory')
        return data[key]
    roles={r['RoleName'] for r in complete(('iam','list-roles'),'Roles')}
    profiles={r['InstanceProfileName'] for r in complete(('iam','list-instance-profiles'),'InstanceProfiles')}
    policies={r['PolicyName'] for r in complete(('iam','list-policies','--scope','Local'),'Policies')}
    buckets={r['Name'] for r in complete(('s3api','list-buckets'),'Buckets')}
    functions={r['FunctionName'] for r in complete(('lambda','list-functions'),'Functions')}
    schedules={r['Name'] for r in complete(('scheduler','list-schedule-groups'),'ScheduleGroups')}
    logs={r['logGroupName'] for r in complete(('logs','describe-log-groups','--log-group-name-prefix','/aws/lambda/'+FUNCTION),'logGroups')}
    return ({'role:'+x for x in roles.intersection(ROLES)}
            |{'policy:'+x for x in policies.intersection('rag-code647aws-'+p for p in POLICIES)}
            | ({'profile'} if GUEST in profiles else set())
            | ({'bucket'} if bucket(c) in buckets else set())
            | ({'function'} if FUNCTION in functions else set())
            | ({'scheduler'} if CONTROL in schedules else set())
            | ({'logs'} if '/aws/lambda/'+FUNCTION in logs else set()))

def target_absent_without_guard(c):
    """Only for already-retired controls; audit exact run-tagged inventory."""
    a=c['account'];identity=aws('sts','get-caller-identity')
    require(identity['Account']==a and not identity['Arn'].endswith(':root') and f'assumed-role/{ROLE}/' not in identity['Arn'],'Approved non-root owner operator required')
    for op,key in (('describe-instances','Reservations'),('describe-volumes','Volumes'),
                   ('describe-vpcs','Vpcs'),('describe-subnets','Subnets'),
                   ('describe-internet-gateways','InternetGateways'),('describe-route-tables','RouteTables'),
                   ('describe-security-groups','SecurityGroups'),('describe-key-pairs','KeyPairs')):
        data=aws('ec2',op,'--filters','Name=tag:RunId,Values='+RUN)
        require(not data.get('NextToken') and isinstance(data.get(key),list),'Incomplete target inventory')
        rows=data[key]
        if key=='Reservations':rows=[i for r in rows for i in r['Instances'] if i['State']['Name']!='terminated']
        require(not rows,'Run-tagged target resource still exists; no false teardown')
    groups=aws('scheduler','list-schedule-groups')
    require(not groups.get('NextToken') and 'rag-test-'+RUN not in {x['Name'] for x in groups['ScheduleGroups']},'Native target schedule group still present')

def already_retired(c):
    identity=aws('sts','get-caller-identity')
    require(identity['Account']==c['account'] and not identity['Arn'].endswith(':root') and f'assumed-role/{ROLE}/' not in identity['Arn'],'Approved non-root owner operator required')
    if control_presence(c):return False
    target_absent_without_guard(c)
    return True

def inventory(c,tmp):
    a=c['account'];b=bucket(c)
    identity=aws('sts','get-caller-identity')
    require(identity['Account']==a and not identity['Arn'].endswith(':root') and f'assumed-role/{ROLE}/' not in identity['Arn'],'Approved non-root owner operator required')
    controller_empty(c,tmp);role_readback(c)
    f=aws('lambda','get-function-configuration','--function-name',FUNCTION)
    require(f['FunctionName']==FUNCTION and f['CodeSha256']==c['controller_code_sha256'] and f['Role']==f'arn:aws:iam::{a}:role/rag-modulo/rag-code647aws-cleanup','Unexpected controller code/role')
    require(f['Environment']['Variables']['EXPIRY_UTC']==c['expires_at'],'Wrong controller lease')
    btags=aws('s3api','get-bucket-tagging','--bucket',b,'--expected-bucket-owner',a)['TagSet']
    require({x['Key']:x['Value'] for x in btags}=={'Project':'rag-modulo','RunId':RUN,'Purpose':'oidc-control'},'Wrong guard bucket tags')
    for name in ROLES:
        tags=aws('iam','list-role-tags','--role-name',name)['Tags']
        require({x['Key']:x['Value'] for x in tags}=={'Project':'rag-modulo','RunId':RUN,'Purpose':'oidc-control'},'Wrong temporary role tags')
    log='/aws/lambda/'+FUNCTION
    logs=aws('logs','describe-log-groups','--log-group-name-prefix',log)['logGroups']
    require(len(logs)==1 and logs[0]['logGroupName']==log and logs[0].get('retentionInDays')==1,'Unexpected guard log group')
    schedules=aws('scheduler','list-schedules','--group-name',CONTROL)
    require(not schedules.get('NextToken') and {s['Name'] for s in schedules['Schedules']}<={'expire-first','expire-retry'},'Unexpected guard schedule')
    versions=aws('s3api','list-object-versions','--bucket',b,'--expected-bucket-owner',a)
    require(not versions.get('NextKeyMarker') and not versions.get('IsTruncated'),'Unverified object version completeness')
    rows=versions.get('Versions',[])+versions.get('DeleteMarkers',[])
    require(all(x['Key'] in KEYS and x.get('VersionId') for x in rows),'Unexpected S3 data; refuse delete')
    multipart=aws('s3api','list-multipart-uploads','--bucket',b,'--expected-bucket-owner',a)
    require(not multipart.get('Uploads') and not multipart.get('IsTruncated'),'Unexpected multipart upload')
    for p in POLICIES:
        versions=aws('iam','list-policy-versions','--policy-arn',f'arn:aws:iam::{a}:policy/rag-modulo/rag-code647aws-{p}')
        require([v['VersionId'] for v in versions['Versions']]==['v1'],'Unexpected policy versions')
    return rows,schedules['Schedules']
def main():
    p=argparse.ArgumentParser();p.add_argument('--execute-owner-approved',action='store_true');p.add_argument('--exported-evidence',type=pathlib.Path);p.add_argument('--exported-evidence-sha256');args=p.parse_args()
    c=config(retirement=True);a=c['account'];b=bucket(c)
    if already_retired(c):
        print('Already retired: exact dedicated control names and run-tagged target inventory absent; no mutations. Shared account OIDC provider unchanged.')
        return
    with tempfile.TemporaryDirectory() as d:
        tmp=pathlib.Path(d);rows,schedules=inventory(c,tmp)
        print('Independent target empty; exact role documents, policy versions and S3 keys verified. Guard still present.')
        evidence_rows=[r for r in rows if r['Key']==PREFIX+'evidence.tar.gz']
        if evidence_rows:
            require(args.exported_evidence and args.exported_evidence.is_file() and args.exported_evidence_sha256==sha(args.exported_evidence.read_bytes()),'Preserve and verify private evidence before retiring')
            # Re-read actual private evidence via already authorized owner; no additional owner grant.
            remote=tmp/'evidence.tar.gz';aws('s3api','get-object','--bucket',b,'--key',PREFIX+'evidence.tar.gz','--expected-bucket-owner',a,str(remote))
            require(sha(remote.read_bytes())==args.exported_evidence_sha256,'Exported evidence differs from stored bytes')
        if not args.execute_owner_approved:return
        require(os.environ.get('OWNER_RETIRE_APPROVAL')=='APPROVED code647aws RETIRE '+sha(canonical(c)),'Exact owner retirement approval missing')
        # Stop future deployments before deleting any guard data.
        for policy in POLICIES:
            aws('iam','detach-role-policy','--role-name',ROLE,'--policy-arn',f'arn:aws:iam::{a}:policy/rag-modulo/rag-code647aws-{policy}')
        for s in schedules:aws('scheduler','delete-schedule','--group-name',CONTROL,'--name',s['Name'])
        aws('scheduler','delete-schedule-group','--name',CONTROL)
        aws('lambda','delete-function','--function-name',FUNCTION)
        aws('logs','delete-log-group','--log-group-name','/aws/lambda/'+FUNCTION)
        aws('iam','remove-role-from-instance-profile','--instance-profile-name',GUEST,'--role-name',GUEST)
        aws('iam','delete-instance-profile','--instance-profile-name',GUEST)
        for name,kind in zip(ROLES,KINDS):
            if kind!='deploy':aws('iam','delete-role-policy','--role-name',name,'--policy-name','rag-code647aws-'+kind)
            aws('iam','delete-role','--role-name',name)
        for policy in POLICIES:
            aws('iam','delete-policy','--policy-arn',f'arn:aws:iam::{a}:policy/rag-modulo/rag-code647aws-{policy}')
        # No wildcard object deletions; each previously inventoried exact key/version only.
        for row in rows:
            aws('s3api','delete-object','--bucket',b,'--key',row['Key'],'--version-id',row['VersionId'],'--expected-bucket-owner',a)
        aws('s3api','delete-bucket','--bucket',b,'--expected-bucket-owner',a)
        # Confirm absence by list membership; 403 is not proof of absence.
        role_names={r['RoleName'] for r in aws('iam','list-roles')['Roles']}
        profile_names={r['InstanceProfileName'] for r in aws('iam','list-instance-profiles')['InstanceProfiles']}
        policy_names={r['PolicyName'] for r in aws('iam','list-policies','--scope','Local')['Policies']}
        require(not role_names.intersection(ROLES) and GUEST not in profile_names and not policy_names.intersection('rag-code647aws-'+s for s in POLICIES),'Residual IAM controls')
        require(b not in {r['Name'] for r in aws('s3api','list-buckets')['Buckets']} and FUNCTION not in {r['FunctionName'] for r in aws('lambda','list-functions')['Functions']} and CONTROL not in {r['Name'] for r in aws('scheduler','list-schedule-groups')['ScheduleGroups']} and '/aws/lambda/'+FUNCTION not in {r['logGroupName'] for r in aws('logs','describe-log-groups','--log-group-name-prefix','/aws/lambda/'+FUNCTION)['logGroups']},'Residual control resources; report cleanup incomplete')
        print('Exact AWS control resources absent after verified target deletion. Billing propagation still requires check.')
if __name__=='__main__':main()
