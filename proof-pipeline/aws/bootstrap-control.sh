#!/usr/bin/env bash
# Owner's authorized non-root AWS CloudShell/admin role only. NO compute, upgrade or apply.
set -euo pipefail
unset PYTHONOPTIMIZE
umask 077
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
mode=${1:-preview}
[[ "$mode" == preview || "$mode" == create-control ]] || exit 2
: "${PRIVATE_REPOSITORY:?verified GitHub source repository}" "${PRIVATE_REPOSITORY_ID:?verified immutable repository ID}"
: "${APPROVED_AWS_ACCOUNT_ID:?verified personal paid account ID}"
: "${APPROVED_AMI_ID:?verified Canonical ca-central-1 exact Ubuntu 24.04 AMI}"
: "${APPROVED_SNAPSHOT_ID:?verified root snapshot ID from that AMI}"
: "${APPROVED_EXPIRY_UTC:?owner-approved absolute UTC deadline no more than 3h}"
: "${MEASURED_DEPLOY_SUB:?actual measured separate protected AWS deploy-environment OIDC subject}"
export PRIVATE_REPOSITORY PRIVATE_REPOSITORY_ID APPROVED_AWS_ACCOUNT_ID APPROVED_AMI_ID APPROVED_SNAPSHOT_ID APPROVED_EXPIRY_UTC MEASURED_DEPLOY_SUB
export AWS_REGION=ca-central-1 AWS_DEFAULT_REGION=ca-central-1 AWS_PAGER="" AWS_CLI_AUTO_PROMPT=off
account=$APPROVED_AWS_ACCOUNT_ID
bucket="rag-code647aws-state-$account"
function=rag-code647aws-expiry-cleanup
group=rag-code647aws-control
roles=(rag-code647aws-deploy rag-test-code647aws-expiry rag-code647aws-cleanup rag-code647aws-invoke rag-code647aws-guest)
types=(deploy expiry cleanup invoke guest)
policies=(deploy-network-policy deploy-network-links-policy deploy-compute-policy deploy-lifecycle-policy deploy-transport-policy)
tmp=$(mktemp -d); trap 'rm -rf -- "$tmp"' EXIT
python3 "$here/policy_generator.py" --account "$account" --ami "$APPROVED_AMI_ID" --snapshot "$APPROVED_SNAPSHOT_ID" \
 --expiry "$APPROVED_EXPIRY_UTC" --subject "$MEASURED_DEPLOY_SUB" --repository "$PRIVATE_REPOSITORY" --repository-id "$PRIVATE_REPOSITORY_ID" --directory "$tmp"
# Bind separate owner control approval to exact source, generated policies and scope.
control_digest=$(python3 - "$tmp" "$here" <<'PY_SCOPE'
import hashlib,json,os,pathlib,sys
p=pathlib.Path(sys.argv[1]); root=pathlib.Path(sys.argv[2])
h=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
scope={k:os.environ[k] for k in ("APPROVED_AWS_ACCOUNT_ID","APPROVED_AMI_ID","APPROVED_SNAPSHOT_ID","APPROVED_EXPIRY_UTC","MEASURED_DEPLOY_SUB","PRIVATE_REPOSITORY","PRIVATE_REPOSITORY_ID")}
scope["policies"]={x.name:h(x) for x in sorted(p.glob("*.json"))}
scope["code"]={x:h(root/x) for x in ("bootstrap-control.sh","policy_generator.py","simulate_policy.py","cleanup_handler.py")}
print(hashlib.sha256(json.dumps(scope,sort_keys=True,separators=(",",":")).encode()).hexdigest())
PY_SCOPE
)
# Preview is entirely local.
if [[ "$mode" == preview ]]; then
  printf 'Exact control scope digest: %s\n' "$control_digest"
  printf 'Proposed control only: private S3 state bucket, 5 run-specific roles, 5 scoped managed deploy policies, 1 dedicated EC2 guest instance profile, 1 Lambda + log group, 1 scheduler group + 2 one-shot cleanup schedules. NO compute.\n'
  for json in "$tmp"/*.json; do printf '\n%s\n' "$(basename "$json")"; cat "$json"; done
  exit 0
fi
: "${OWNER_CONTROL_APPROVAL:?exact owner control scope separately approved}"
[[ "$OWNER_CONTROL_APPROVAL" == "APPROVED code647aws CONTROL $control_digest" ]]
# Confirm paid plan, account, non-root operator, exact AMI, quota and regional offering first.
aws sts get-caller-identity --output json > "$tmp/identity.json"
aws freetier get-account-plan-state --region us-east-1 \
 --query '{accountId:accountId,accountPlanType:accountPlanType,accountPlanStatus:accountPlanStatus}' --output json > "$tmp/account-plan.json"
aws ec2 describe-images --owners 099720109477 --image-ids "$APPROVED_AMI_ID" --output json > "$tmp/image.json"
aws ec2 describe-instance-type-offerings --location-type region --filters Name=instance-type,Values=m6a.4xlarge --output json > "$tmp/offering.json"
aws service-quotas get-service-quota --service-code ec2 --quota-code L-1216C47A --output json > "$tmp/quota.json"
aws ec2 describe-instances --filters Name=instance-state-name,Values=pending,running,stopping,stopped --output json > "$tmp/instances.json"
aws ec2 describe-capacity-reservations --filters Name=state,Values=active,pending --output json > "$tmp/reservations.json"
python3 - "$tmp" <<'PY'
import json,os,pathlib,sys,datetime
p=pathlib.Path(sys.argv[1]); load=lambda n:json.loads((p/n).read_text())
a=os.environ["APPROVED_AWS_ACCOUNT_ID"]; i=load("identity.json"); plan=load("account-plan.json")
assert i["Account"]==a and not i["Arn"].endswith(":root"),"Use approved non-root admin only"
assert plan=={"accountId":a,"accountPlanType":"PAID","accountPlanStatus":"ACTIVE"},"Paid active account not confirmed; NEVER upgrade here"
images=load("image.json")["Images"]; assert len(images)==1
im=images[0]; assert im["ImageId"]==os.environ["APPROVED_AMI_ID"] and im["OwnerId"]=="099720109477"
assert im["Name"].startswith("ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-")
assert im["Architecture"]=="x86_64" and im["RootDeviceType"]=="ebs" and im["VirtualizationType"]=="hvm" and im["State"]=="available"
roots=[x for x in im["BlockDeviceMappings"] if x["DeviceName"]==im["RootDeviceName"]]
assert len(roots)==1 and roots[0]["Ebs"]["SnapshotId"]==os.environ["APPROVED_SNAPSHOT_ID"]
assert any(x["InstanceType"]=="m6a.4xlarge" and x["Location"]=="ca-central-1" for x in load("offering.json")["InstanceTypeOfferings"])
q=load("quota.json")["Quota"]; assert q["QuotaCode"]=="L-1216C47A" and q["ServiceCode"]=="ec2" and q["Value"]>=16
assert not load("instances.json")["Reservations"] and not load("reservations.json")["CapacityReservations"],"Nonempty regional compute account; independently review available quota"
end=datetime.datetime.fromisoformat(os.environ["APPROVED_EXPIRY_UTC"]); now=datetime.datetime.now(datetime.timezone.utc)
assert 90*60 <= (end-now).total_seconds() <= 3*3600,"Insufficient or excessive approved remaining lease"
print("Paid account, no active/stopped instances or capacity reservations, exact Canonical AMI and 16-vCPU offering/quota verified.")
PY
# No name collisions: fail closed instead of modifying existing resources.
for role in "${roles[@]}"; do
  [[ -z "$(aws iam list-roles --query "Roles[?RoleName=='$role'].RoleName" -o text)" ]] || { echo "Role collision: $role"; exit 1; }
done
for policy in "${policies[@]}"; do
  [[ -z "$(aws iam list-policies --scope Local --query "Policies[?PolicyName=='rag-code647aws-$policy'].PolicyName" -o text)" ]] || { echo 'Policy collision'; exit 1; }
done
[[ -z "$(aws s3api list-buckets --query "Buckets[?Name=='$bucket'].Name" -o text)" ]] || { echo 'Owned state bucket collision'; exit 1; }
[[ -z "$(aws lambda list-functions --query "Functions[?FunctionName=='$function'].FunctionName" -o text)" ]] || { echo 'Lambda collision'; exit 1; }
[[ -z "$(aws scheduler list-schedule-groups --query "ScheduleGroups[?Name=='$group'||Name=='rag-test-code647aws'].Name" -o text)" ]] || { echo 'Scheduler group collision'; exit 1; }
log_group="/aws/lambda/$function"
[[ -z "$(aws logs describe-log-groups --log-group-name-prefix "$log_group" --query "logGroups[?logGroupName=='$log_group'].logGroupName" -o text)" ]] || { echo 'Log group collision'; exit 1; }
[[ -z "$(aws iam list-instance-profiles --query "InstanceProfiles[?InstanceProfileName=='rag-code647aws-guest'].InstanceProfileName" -o text)" ]] || { echo 'Guest profile collision'; exit 1; }
# Existing exact GitHub provider should be established by earlier proof.
provider="arn:aws:iam::$account:oidc-provider/token.actions.githubusercontent.com"
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$provider" --output json |
 python3 -c 'import json,sys; r=json.load(sys.stdin); assert r["Url"]=="token.actions.githubusercontent.com" and "sts.amazonaws.com" in r["ClientIDList"],"Wrong existing GitHub OIDC provider"'
# No tagged run resources may predate the controller.
for command in describe-vpcs describe-subnets describe-volumes describe-internet-gateways describe-route-tables describe-security-groups describe-key-pairs; do
  aws ec2 "$command" --filters Name=tag:RunId,Values=code647aws --output json | python3 -c 'import json,sys; r=json.load(sys.stdin); assert all(not v for k,v in r.items() if k!="ResponseMetadata"),"Existing tagged run resource; stop"'
done
# Owner-approved management only; any partial failure remains visible, never blind retry.
for i in "${!roles[@]}"; do
  duration=3600; [[ $i != 0 ]] || duration=10800
  aws iam create-role --role-name "${roles[$i]}" --path /rag-modulo/ --max-session-duration "$duration" \
   --assume-role-policy-document "file://$tmp/${types[$i]}-trust.json" \
   --tags Key=Project,Value=rag-modulo Key=RunId,Value=code647aws Key=Purpose,Value=oidc-control --output none
done
for policy in "${policies[@]}"; do
  arn=$(aws iam create-policy --policy-name "rag-code647aws-$policy" --path /rag-modulo/ \
    --policy-document "file://$tmp/$policy.json" --query Policy.Arn -o text)
  [[ "$arn" == "arn:aws:iam::$account:policy/rag-modulo/rag-code647aws-$policy" ]]
  aws iam attach-role-policy --role-name rag-code647aws-deploy --policy-arn "$arn"
done
for i in 1 2 3 4; do
  aws iam put-role-policy --role-name "${roles[$i]}" --policy-name "rag-code647aws-${types[$i]}" \
    --policy-document "file://$tmp/${types[$i]}-policy.json"
done
# New dedicated guest profile, exactly one scoped role; no SSH keys.
aws iam create-instance-profile --instance-profile-name rag-code647aws-guest --path /rag-modulo/ --tags Key=Project,Value=rag-modulo Key=RunId,Value=code647aws --output none
aws iam add-role-to-instance-profile --instance-profile-name rag-code647aws-guest --role-name rag-code647aws-guest
aws iam get-instance-profile --instance-profile-name rag-code647aws-guest --output json > "$tmp/guest-profile.json"
# Verify trusts and exact role policies before issuing any session or control.
for i in "${!roles[@]}"; do
  aws iam get-role --role-name "${roles[$i]}" --output json > "$tmp/${types[$i]}-observed-role.json"
  aws iam list-attached-role-policies --role-name "${roles[$i]}" --output json > "$tmp/${types[$i]}-attached.json"
  aws iam list-role-policies --role-name "${roles[$i]}" --output json > "$tmp/${types[$i]}-inline.json"
  if [[ $i != 0 ]]; then
    aws iam get-role-policy --role-name "${roles[$i]}" --policy-name "rag-code647aws-${types[$i]}" --output json > "$tmp/${types[$i]}-observed-policy.json"
  fi
done
for policy in "${policies[@]}"; do
  aws iam get-policy-version --policy-arn "arn:aws:iam::$account:policy/rag-modulo/rag-code647aws-$policy" --version-id v1 --output json > "$tmp/$policy-observed.json"
done
python3 - "$tmp" <<'PY'
import json,os,pathlib,sys
p=pathlib.Path(sys.argv[1]); load=lambda n:json.loads((p/n).read_text())
a=os.environ["APPROVED_AWS_ACCOUNT_ID"]
for t,role in [("deploy","rag-code647aws-deploy"),("expiry","rag-test-code647aws-expiry"),("cleanup","rag-code647aws-cleanup"),("invoke","rag-code647aws-invoke"),("guest","rag-code647aws-guest")]:
 r=load(f"{t}-observed-role.json")["Role"]
 assert r["Arn"]==f"arn:aws:iam::{a}:role/rag-modulo/{role}" and r["AssumeRolePolicyDocument"]==load(f"{t}-trust.json") and r["MaxSessionDuration"]==(10800 if t=="deploy" else 3600)
 attached=load(f"{t}-attached.json")["AttachedPolicies"]; inline=load(f"{t}-inline.json")["PolicyNames"]
 if t=="deploy":
  expected={f"arn:aws:iam::{a}:policy/rag-modulo/rag-code647aws-deploy-{name}-policy" for name in ("network","network-links","compute","lifecycle","transport")}
  assert {x["PolicyArn"] for x in attached}==expected and not inline
 else:
  assert not attached and inline==[f"rag-code647aws-{t}"]
  assert load(f"{t}-observed-policy.json")["PolicyDocument"]==load(f"{t}-policy.json")
for t in ("network","network-links","compute","lifecycle","transport"):
 assert load(f"deploy-{t}-policy-observed.json")["PolicyVersion"]["Document"]==load(f"deploy-{t}-policy.json")
profile=load("guest-profile.json")["InstanceProfile"]
assert profile["Arn"]==f"arn:aws:iam::{a}:instance-profile/rag-modulo/rag-code647aws-guest" and [r["Arn"] for r in profile["Roles"]]==[f"arn:aws:iam::{a}:role/rag-modulo/rag-code647aws-guest"]
print("Five exact trusts, nine role policy documents, and single guest instance profile verified.")
PY
# Verify representative allows and denies with AWS policy simulator (not live API access proof).
python3 "$here/simulate_policy.py" --account "$account" --ami "$APPROVED_AMI_ID" --expiry "$APPROVED_EXPIRY_UTC"
# Dedicated private encrypted state; no objects are public and no keys are created.
aws s3api create-bucket --bucket "$bucket" --region ca-central-1 --create-bucket-configuration LocationConstraint=ca-central-1 --output none
aws s3api put-public-access-block --bucket "$bucket" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$bucket" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws s3api put-bucket-versioning --bucket "$bucket" --versioning-configuration Status=Enabled
aws s3api put-bucket-policy --bucket "$bucket" --policy "file://$tmp/bucket-policy.json"
aws s3api put-bucket-tagging --bucket "$bucket" --tagging '{"TagSet":[{"Key":"Project","Value":"rag-modulo"},{"Key":"RunId","Value":"code647aws"},{"Key":"Purpose","Value":"oidc-control"}]}'
# Confirm public access block, encryption, versioning and exact bucket policy.
aws s3api get-public-access-block --bucket "$bucket" --output json | python3 -c 'import json,sys; assert all(json.load(sys.stdin)["PublicAccessBlockConfiguration"].values())'
aws s3api get-bucket-encryption --bucket "$bucket" --output json | python3 -c 'import json,sys; assert json.load(sys.stdin)["ServerSideEncryptionConfiguration"]["Rules"][0]["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"]=="AES256"'
[[ "$(aws s3api get-bucket-versioning --bucket "$bucket" --query Status -o text)" == Enabled ]]
aws s3api get-bucket-policy --bucket "$bucket" --output json | python3 -c 'import json,sys; assert json.loads(json.load(sys.stdin)["Policy"])==json.load(open(sys.argv[1]))' "$tmp/bucket-policy.json"
# Independent cleanup controller: no VM exists yet.
aws logs create-log-group --log-group-name "$log_group"
aws logs put-retention-policy --log-group-name "$log_group" --retention-in-days 1
aws scheduler create-schedule-group --name "$group" --tags Key=Project,Value=rag-modulo Key=RunId,Value=code647aws Key=Purpose,Value=oidc-control --output none
python3 - "$tmp" "$here" <<'PY'
import datetime, json, os, pathlib,sys,zipfile
p=pathlib.Path(sys.argv[1]); root=pathlib.Path(sys.argv[2])
end=datetime.datetime.fromisoformat(os.environ["APPROVED_EXPIRY_UTC"])
first=end-datetime.timedelta(minutes=25); retry=end-datetime.timedelta(minutes=10)
fmt=lambda v:v.strftime("%Y-%m-%dT%H:%M:%SZ")
(p/"cutoffs").write_text(f"{fmt(first)}\n{fmt(retry)}\n")
(p/"lambda-env.json").write_text(json.dumps({"Variables":{"APPROVED_ACCOUNT_ID":os.environ["APPROVED_AWS_ACCOUNT_ID"],"EXPIRY_UTC":fmt(end),"CLEANUP_NOT_BEFORE_UTC":fmt(first)}}))
with zipfile.ZipFile(p/"cleanup.zip","w",compression=zipfile.ZIP_DEFLATED) as z:z.write(root/"cleanup_handler.py","cleanup_handler.py")
function=f'arn:aws:lambda:ca-central-1:{os.environ["APPROVED_AWS_ACCOUNT_ID"]}:function:rag-code647aws-expiry-cleanup'
role=f'arn:aws:iam::{os.environ["APPROVED_AWS_ACCOUNT_ID"]}:role/rag-modulo/rag-code647aws-invoke'
(p/"target.json").write_text(json.dumps({"Arn":function,"RoleArn":role,"Input":json.dumps({"mode":"cleanup","run_id":"code647aws"}),"RetryPolicy":{"MaximumEventAgeInSeconds":600,"MaximumRetryAttempts":1}}))
PY
sleep 15 # IAM propagation; a real failure stops, no blind retry.
aws lambda create-function --function-name "$function" --runtime python3.12 --handler cleanup_handler.lambda_handler \
 --role "arn:aws:iam::$account:role/rag-modulo/rag-code647aws-cleanup" --zip-file "fileb://$tmp/cleanup.zip" \
 --timeout 600 --memory-size 256 --environment "file://$tmp/lambda-env.json" --tags Project=rag-modulo,RunId=code647aws,Purpose=oidc-control --output none
aws lambda wait function-active-v2 --function-name "$function"
expected_code=$(python3 -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha256(open(sys.argv[1],"rb").read()).digest()).decode())' "$tmp/cleanup.zip")
[[ "$(aws lambda get-function-configuration --function-name "$function" --query CodeSha256 -o text)" == "$expected_code" ]]
echo "Private controller exact code digest verified: $expected_code"
# Verify Lambda actually sees only the empty tagged run before arming.
aws lambda invoke --function-name "$function" --cli-binary-format raw-in-base64-out \
 --payload '{"mode":"verify","run_id":"code647aws"}' "$tmp/verify.json" --output json > "$tmp/invoke-meta.json"
python3 - "$tmp" <<'PY'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]);m=json.loads((p/"invoke-meta.json").read_text());r=json.loads((p/"verify.json").read_text())
assert m["StatusCode"]==200 and "FunctionError" not in m and r["account_verified"] and r["empty"] and r["run_id"]=="code647aws"
print("Independent Lambda real read-only verification of EMPTY run succeeded.")
PY
# Two exact one-time schedules BEFORE any EC2 creation.
mapfile -t cutoff < "$tmp/cutoffs"
for i in 0 1; do
  name=expire-first; [[ $i == 1 ]] && name=expire-retry
  aws scheduler create-schedule --name "$name" --group-name "$group" --schedule-expression "at(${cutoff[$i]%Z})" \
    --schedule-expression-timezone UTC --flexible-time-window '{"Mode":"OFF"}' --state ENABLED \
    --action-after-completion DELETE --target "file://$tmp/target.json" --output none
  aws scheduler get-schedule --name "$name" --group-name "$group" --output json > "$tmp/$name.json"
done
python3 - "$tmp" <<'PY'
import json,pathlib,sys
p=pathlib.Path(sys.argv[1]); target=json.loads((p/"target.json").read_text()); cutoffs=(p/"cutoffs").read_text().splitlines()
for name,t in zip(("expire-first","expire-retry"),cutoffs):
 s=json.loads((p/f"{name}.json").read_text()); assert s["GroupName"]=="rag-code647aws-control" and s["State"]=="ENABLED" and s["ScheduleExpression"]==f"at({t[:-1]})" and s["ScheduleExpressionTimezone"]=="UTC" and s["ActionAfterCompletion"]=="DELETE"
 assert s["FlexibleTimeWindow"]["Mode"]=="OFF" and all(s["Target"][key]==value for key,value in target.items())
print("Both independent cleanup schedules VERIFIED before any EC2 creation.")
PY
printf 'CONTROL ONLY ready; no plan/apply performed. PRIVATE identifiers (not credentials):\n'
printf 'AWS_ACCOUNT_ID=%s\nAWS_DEPLOY_ROLE_ARN=arn:aws:iam::%s:role/rag-modulo/rag-code647aws-deploy\nAWS_STATE_BUCKET=%s\nAPPROVED_EXPIRY_UTC=%s\nAPPROVED_CONTROLLER_CODE_SHA256=%s\n' "$account" "$account" "$bucket" "$APPROVED_EXPIRY_UTC" "$expected_code"
printf 'Owner: do not apply before independent exact plan review.\n'
