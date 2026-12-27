#!/usr/bin/env bash
# Owner-authorized proof-only trust + read permissions. No deployment or account upgrade.
set -euo pipefail
umask 077
mode=${1:-preview}
[[ "$mode" == preview || "$mode" == apply-readonly ]] || exit 2
: "${APPROVED_AWS_ACCOUNT_ID:?Set the verified personal AWS account ID privately}"
[[ "$APPROVED_AWS_ACCOUNT_ID" =~ ^[0-9]{12}$ ]] || exit 2
export APPROVED_AWS_ACCOUNT_ID
export AWS_REGION=ca-central-1 AWS_DEFAULT_REGION=ca-central-1 AWS_PAGER="" AWS_CLI_AUTO_PROMPT=off
ROLE=rag-oidc-proof-647-readonly
SUBJECT=repo:manavgup/rag_modulo:environment:rag-cloud-proof-aws
PROVIDER="arn:aws:iam::$APPROVED_AWS_ACCOUNT_ID:oidc-provider/token.actions.githubusercontent.com"
QUOTA="arn:aws:servicequotas:ca-central-1:$APPROVED_AWS_ACCOUNT_ID:ec2/L-1216C47A"
export ROLE SUBJECT PROVIDER QUOTA
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
python3 - "$temp" <<'PY'
import json, os, pathlib, sys
p=pathlib.Path(sys.argv[1])
trust={"Version":"2012-10-17","Statement":[{
 "Effect":"Allow","Principal":{"Federated":os.environ["PROVIDER"]},
 "Action":"sts:AssumeRoleWithWebIdentity","Condition":{"StringEquals":{
 "token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
 "token.actions.githubusercontent.com:sub":os.environ["SUBJECT"]}}}]}
actions=["sts:GetCallerIdentity","ec2:DescribeInstanceTypeOfferings","servicequotas:GetServiceQuota","freetier:GetAccountPlanState"]
ca=actions[1:3]
policy={"Version":"2012-10-17","Statement":[
 {"Effect":"Deny","NotAction":actions,"Resource":"*"},
 {"Effect":"Deny","Action":ca,"Resource":"*","Condition":{"StringNotEquals":{"aws:RequestedRegion":"ca-central-1"}}},
 {"Effect":"Deny","Action":actions[2],"NotResource":os.environ["QUOTA"]},
 {"Effect":"Deny","Action":actions[3],"Resource":"*","Condition":{"StringNotEquals":{"aws:RequestedRegion":"us-east-1"}}},
 {"Effect":"Allow","Action":actions[0],"Resource":"*"},
 {"Effect":"Allow","Action":actions[1],"Resource":"*","Condition":{"StringEquals":{"aws:RequestedRegion":"ca-central-1"}}},
 {"Effect":"Allow","Action":actions[2],"Resource":os.environ["QUOTA"],"Condition":{"StringEquals":{"aws:RequestedRegion":"ca-central-1"}}},
 {"Effect":"Allow","Action":actions[3],"Resource":"*","Condition":{"StringEquals":{"aws:RequestedRegion":"us-east-1"}}}
]}
(p/"trust.json").write_text(json.dumps(trust,indent=2))
(p/"readonly.json").write_text(json.dumps(policy,indent=2))
PY
if [[ "$mode" == preview ]]; then
  printf 'Proposed ONLY /rag-modulo/%s, max session 3600s, requested 900s.\n' "$ROLE"
  cat "$temp/trust.json" "$temp/readonly.json"
  exit 0
fi
# Only the approved personal account; refuse root credentials.
identity=$(aws sts get-caller-identity --region ca-central-1 --output json)
printf '%s' "$identity" | python3 -c 'import json,os,sys; v=json.load(sys.stdin); assert v["Account"]==os.environ["APPROVED_AWS_ACCOUNT_ID"] and not v["Arn"].endswith(":root"), "Wrong account or root identity: use authorized non-root admin session"'
[[ -z "$(aws iam list-roles --query "Roles[?RoleName=='$ROLE'].RoleName" --output text)" ]] || { echo 'Role already exists; stop, inspect manually'; exit 1; }
existing_provider=$(aws iam list-open-id-connect-providers --query "OpenIDConnectProviderList[?Arn=='$PROVIDER'].Arn" --output text)
if [[ -n "$existing_provider" ]]; then
  aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER" --output json |
    python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["Url"]=="token.actions.githubusercontent.com" and "sts.amazonaws.com" in d["ClientIDList"], "Existing provider differs; stop"'
else
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com --output json >/dev/null
fi
aws iam create-role --role-name "$ROLE" --path /rag-modulo/ \
 --assume-role-policy-document "file://$temp/trust.json" --max-session-duration 3600 \
 --tags Key=Project,Value=rag-modulo Key=RunId,Value=oidc647 Key=Purpose,Value=proof-readonly --output json >/dev/null
aws iam put-role-policy --role-name "$ROLE" --policy-name rag-proof-647-readonly --policy-document "file://$temp/readonly.json"
# Independently observe exact persisted policies and ensure no other policy attachments.
aws iam get-role --role-name "$ROLE" --output json > "$temp/actual-role.json"
aws iam get-role-policy --role-name "$ROLE" --policy-name rag-proof-647-readonly --output json > "$temp/actual-policy.json"
aws iam list-role-policies --role-name "$ROLE" --output json > "$temp/actual-inline.json"
aws iam list-attached-role-policies --role-name "$ROLE" --output json > "$temp/actual-attached.json"
python3 - "$temp" <<'PY'
import json,os,pathlib,sys
p=pathlib.Path(sys.argv[1])
load=lambda name:json.loads((p/name).read_text())
role=load("actual-role.json")["Role"]
assert role["Arn"]==f'arn:aws:iam::{os.environ["APPROVED_AWS_ACCOUNT_ID"]}:role/rag-modulo/{os.environ["ROLE"]}'
assert role["AssumeRolePolicyDocument"]==load("trust.json")
assert role["MaxSessionDuration"]==3600
assert load("actual-policy.json")["PolicyDocument"]==load("readonly.json")
assert load("actual-inline.json")["PolicyNames"]==["rag-proof-647-readonly"]
assert load("actual-attached.json")["AttachedPolicies"]==[]
print("Read-only role trust and policy verified, no additional policies.")
print("Private GitHub environment identifiers (not access credentials):")
print("AWS_ACCOUNT_ID="+os.environ["APPROVED_AWS_ACCOUNT_ID"])
print("AWS_ROLE_ARN="+role["Arn"])
PY
