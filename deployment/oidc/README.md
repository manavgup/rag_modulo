# Cloud OIDC manual read-only preflight (AWS and Azure)

This workflow is separate from [#833](https://github.com/manavgup/rag_modulo/pull/833).
It establishes and proves scoped temporary authentication. It does **not**
deploy, request quotas, upgrade an account, create state storage, build a
Terraform plan, publish images or authorize any paid operation.

## Run 1 — claims only, no provider credentials required

The repository owner first prepares the two GitHub Environments:

* `rag-cloud-smoke-aws`
* `rag-cloud-smoke-azure`

Both require approval by the owner, reject admin bypass, allow only the exact
branch `main` (no tags), and contain no repository-wide secrets. Do not
recreate a deleted environment without reapplying protections. After this PR
is reviewed and merged, manually dispatch **Cloud OIDC read-only preflight**
from `main`, select the provider and keep the default `claims` mode. The
owner approves that job. Repeat once for the other provider. The workflow
prints the actual public subject claim after validating the exact canonical
repository/owner IDs, main ref, audience, issuer, event and environment.
It never prints the JWT. The claim-only run does not authenticate to AWS or
Azure. Do not grant cloud trust until this real evidence exists.

The expected GitHub subject is one of two exact repository-specific forms:
older legacy subject or immutable repo/owner-ID subject. The measured claim
is the **only** subject allowed in the provider trust; do not put both forms
or a wildcard in the trust policy. If the actual claim differs, stop and
review custom claims before changing anything.

For reference:
[GitHub OIDC claim formats](https://docs.github.com/en/actions/reference/security/oidc) and
[GitHub environment protection rules](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).

## Owner-reviewed bootstrap — no deployment rights

Perform this once in your **own** authenticated cloud shell after reviewing the
exact account and scope below. These examples are proposed owner commands,
**not executed by the workflow**, and require separate owner approval of the
identity/role/group creation and read-only grants. No permanent credential,
password, MFA code, access key or client secret is required or shared.
All examples execute in Bash. Do not put account IDs in the source repo.
Do not run against a corporate account, default account without validation,
or existing non-sandbox resource group.

### AWS (Canada Central)

Use the personal AWS CloudShell. The Free/Paid account plan and credits must
be checked independently; never upgrade the plan automatically. Set the
account ID privately and paste the measured public subject. The deliberately
fixed role name is only for this read-only preflight. If it exists, stop
and review its exact trust and permissions rather than silently reusing it.

```bash
set -euo pipefail
umask 077
export AWS_REGION=ca-central-1 AWS_DEFAULT_REGION=ca-central-1 AWS_PAGER=""
read -r -p 'Verified personal AWS account ID: ' ACCOUNT
read -r -p 'Measured AWS GitHub job subject: ' SUBJECT
[[ "$ACCOUNT" =~ ^[0-9]{12}$ ]]
[[ "$SUBJECT" == 'repo:manavgup/rag_modulo:environment:rag-cloud-smoke-aws' ||
   "$SUBJECT" == 'repo:manavgup@22166641/rag_modulo@796125713:environment:rag-cloud-smoke-aws' ]]
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$ACCOUNT" ]]
ROLE=rag-oidc-preflight
[[ -z "$(aws iam list-roles --query "Roles[?RoleName=='$ROLE'].RoleName" --output text)" ]]
PROVIDER="arn:aws:iam::$ACCOUNT:oidc-provider/token.actions.githubusercontent.com"
existing=$(aws iam list-open-id-connect-providers --query   "OpenIDConnectProviderList[?Arn=='$PROVIDER'].Arn" --output text)
if [[ -n "$existing" ]]; then
  aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$PROVIDER"     --output json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["Url"]=="token.actions.githubusercontent.com" and "sts.amazonaws.com" in d["ClientIDList"]'
fi
# Review exact account, subject and policy below before confirming.
read -r -p 'Type CREATE READONLY AWS to create the OIDC role: ' confirm
[[ "$confirm" == 'CREATE READONLY AWS' ]]
if [[ -z "$existing" ]]; then
  aws iam create-open-id-connect-provider     --url https://token.actions.githubusercontent.com     --client-id-list sts.amazonaws.com --output json >/dev/null
fi
temp=$(mktemp -d)
trap 'rm -rf -- "$temp"' EXIT
export ACCOUNT SUBJECT PROVIDER
python3 - "$temp" <<'PY'
import json, os, pathlib, sys
p = pathlib.Path(sys.argv[1])
trust = {"Version":"2012-10-17","Statement":[{
    "Effect":"Allow","Principal":{"Federated":os.environ["PROVIDER"]},
    "Action":"sts:AssumeRoleWithWebIdentity",
    "Condition":{"StringEquals":{
        "token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub":os.environ["SUBJECT"]}}}]}
read_actions = ["sts:GetCallerIdentity","ec2:DescribeInstanceTypeOfferings",
                "servicequotas:GetServiceQuota"]
policy = {"Version":"2012-10-17","Statement":[
    {"Effect":"Deny","NotAction":read_actions,"Resource":"*"},
    {"Effect":"Deny","Action":read_actions[1:],"Resource":"*",
     "Condition":{"StringNotEquals":{"aws:RequestedRegion":"ca-central-1"}}},
    {"Effect":"Allow","Action":read_actions[0],"Resource":"*"},
    {"Effect":"Allow","Action":read_actions[1],"Resource":"*",
     "Condition":{"StringEquals":{"aws:RequestedRegion":"ca-central-1"}}},
    {"Effect":"Allow","Action":read_actions[2],
     "Resource":f"arn:aws:servicequotas:ca-central-1:{os.environ['ACCOUNT']}:ec2/L-1216C47A",
     "Condition":{"StringEquals":{"aws:RequestedRegion":"ca-central-1"}}}
]}
(p/"trust.json").write_text(json.dumps(trust))
(p/"readonly.json").write_text(json.dumps(policy))
PY
aws iam create-role --role-name "$ROLE" --path /rag-modulo/   --assume-role-policy-document "file://$temp/trust.json"   --max-session-duration 3600 --tags Key=Project,Value=rag-modulo   Key=Purpose,Value=oidc-readonly --output json >/dev/null
aws iam put-role-policy --role-name "$ROLE" --policy-name rag-cloud-readonly   --policy-document "file://$temp/readonly.json"
# Inspect the exact role and inline policy privately before configuring GitHub.
aws iam get-role --role-name "$ROLE" --output json
aws iam get-role-policy --role-name "$ROLE" --policy-name rag-cloud-readonly --output json
```

The allowlist admits only caller identity, regional EC2 instance offerings and
one quota. EC2 DescribeInstanceTypeOfferings has no resource-specific ARN
and requires `Resource: "*"`; its action and region are restricted. Quota
access is scoped to the one standard on-demand vCPU quota ARN. The explicit
deny of other actions blocks future accidental permission additions, including
EC2 creation/termination and IAM administration. The actual federated session
requests 900 seconds. Policy semantics and actual cloud acceptance still need
verification after owner setup. See
[AWS Service Quotas permissions](https://docs.aws.amazon.com/service-authorization/latest/reference/list_service-quotas.html)
and [AWS IAM OIDC trust](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html).

Only under the **AWS environment**, set protected environment variable
`RAG_CLOUD_EXPECTED_SUB` to that measured subject. To avoid public workflow
logs revealing personal identifiers, put the following **identifiers (not
credentials)** in encrypted environment secrets:

* `AWS_ACCOUNT_ID` — confirmed personal account ID
* `AWS_ROLE_ARN` — `arn:aws:iam::<account>:role/rag-modulo/rag-oidc-preflight`

Do not create an AWS access key. Do not attach AdministratorAccess or other
policies. No state exists yet.

### Azure (Canada Central)

Use the personal Azure CloudShell with **no storage account required**. This
creates two empty resource groups and a preflight UAMI in the control group
only. No VM or storage is created. Provider registration or the quota request
is separate from this setup and must be handled by the owner. Existing groups,
identities or name collisions are not reused. Review and authorize the exact
target group and Reader assignment (no subscription-wide privilege).

```bash
set -euo pipefail
read -r -p 'Verified personal subscription ID: ' SUB
read -r -p 'Measured Azure GitHub job subject: ' SUBJECT
read -r -p 'Unique lowercase 6–24 character run ID: ' RUN_ID
[[ "$SUB" =~ ^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$ ]]
[[ "$RUN_ID" =~ ^[a-z0-9][a-z0-9-]{4,22}[a-z0-9]$ ]]
[[ "$SUBJECT" == 'repo:manavgup/rag_modulo:environment:rag-cloud-smoke-azure' ||
   "$SUBJECT" == 'repo:manavgup@22166641/rag_modulo@796125713:environment:rag-cloud-smoke-azure' ]]
az account set --subscription "$SUB"
[[ "$(az account show --query id -o tsv)" == "$SUB" ]]
[[ "$(az account show --query state -o tsv)" == Enabled ]]
[[ "$(az provider show --namespace Microsoft.ManagedIdentity --query registrationState -o tsv)" == Registered ]]
CONTROL="rag-cloud-control-$RUN_ID"
TARGET="rag-ephemeral-$RUN_ID"
for name in "$CONTROL" "$TARGET"; do
  [[ "$(az group exists --name "$name" -o tsv)" == false ]]
done
read -r -p 'Type CREATE READONLY AZURE to create the two empty groups and Reader UAMI: ' confirm
[[ "$confirm" == 'CREATE READONLY AZURE' ]]
az group create --name "$CONTROL" --location canadacentral   --tags project=rag-modulo purpose=oidc-control "run_id=$RUN_ID" --output none
az group create --name "$TARGET" --location canadacentral   --tags project=rag-modulo purpose=ephemeral-compose-smoke "run_id=$RUN_ID" --output none
az identity create --name rag-oidc-preflight --resource-group "$CONTROL"   --location canadacentral --tags project=rag-modulo purpose=oidc-readonly "run_id=$RUN_ID" --output none
az identity federated-credential create --name github-preflight   --identity-name rag-oidc-preflight --resource-group "$CONTROL"   --issuer https://token.actions.githubusercontent.com --subject "$SUBJECT"   --audiences api://AzureADTokenExchange --output none
PRINCIPAL=$(az identity show --resource-group "$CONTROL" --name rag-oidc-preflight --query principalId -o tsv)
SCOPE=$(az group show --name "$TARGET" --query id -o tsv)
[[ "${SCOPE,,}" == "/subscriptions/${SUB,,}/resourcegroups/${TARGET,,}" ]]
az role assignment create --assignee-object-id "$PRINCIPAL"   --assignee-principal-type ServicePrincipal --role Reader --scope "$SCOPE" --output none
az identity show --name rag-oidc-preflight --resource-group "$CONTROL"   --query '{client:clientId,tenant:tenantId}' -o table
az role assignment list --assignee-object-id "$PRINCIPAL" --scope "$SCOPE"   --fill-principal-name false -o table
```

Under the **Azure environment**, set variable `RAG_CLOUD_EXPECTED_SUB` to the
measured claim; protect personal identifiers using environment secrets
`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` and
`AZURE_TARGET_RESOURCE_GROUP` (exact `rag-ephemeral-<run-id>`).
Do not create any client secret. Reader is at only the disposable group,
not the control group, not other groups, not subscription Contributor/Owner.
The identity cannot deploy or delete resources. The earlier approved quota
request and subscription-level regional SKU listings are not within this
group-scoped identity's permission. See
[Azure federated login](https://learn.microsoft.com/azure/developer/github/connect-from-azure-openid-connect)
and [Azure RBAC scope](https://learn.microsoft.com/azure/role-based-access-control/scope-overview).

## Run 2 — authenticate and actual read-only checks

Only after bootstrap review, verified cloud roles and explicit owner approval,
dispatch the corresponding provider with mode `read-only`. Review the environment
request and approve it on GitHub. It first remeasures the claim, demands the
same uniquely configured subject and validates identifier shape; then exchanges
OIDC via pinned provider action releases. No account profile, credential, JWT,
raw provider response or state is uploaded.

* AWS: verifies actual account and assumed read-only role, regional availability
  of the two #833 sizes, and standard on-demand vCPU limit ≥16 (not usage or live
  capacity). A Free account plan may disallow the sizes even if listed. The
  owner must independently check plan entitlement and available quota headroom.
* Azure: verifies actual subscription, tenant and service-principal identity,
  exact tagged empty target group in Canada Central. A 403 or absent group is a
  failure, not a pass. Subscription-level vCPU quota and live SKU restrictions
  require the owner's separate read-only check.

The two jobs intentionally contain no Terraform, provisioning or deletion
operation. Do not repurpose these identities for apply.

## Before any subsequent actual Terraform plan/apply

Use separate explicitly approved, pre-created main-only environments (plan,
apply and delete-only cleanup) and distinct short-lived cloud identities;
inspect actual subject for each, do not authorize wildcard trust. Maintain
owner review, no admin bypass and separately approved immutable saved plan.
Scope Azure write identity only to the **exact unique target group** and the
approved compute/network/expiry resources, never subscription Contributor
or Owner. AWS write role must enforce region, allowed instance type/AMI,
encrypted disk, fixed run tags on creations and existing resources, scoped
IAM pass-role for its exact native expiry scheduler only. Independently review
and simulate AWS policies; wildcard resources only on actions requiring it.

No private state or saved plan in public artifacts. Before apply, approve
encrypted private run-scoped remote state (S3 native locking or Azure Blob
private container), cost cap/expiry and an independent verified delete-only
controller, so a canceled CI job cannot leak running resources. Azure native
auto-shutdown does not delete disks/group; AWS native termination backstop
does not prove all resources absent. #833's test instance is not the public
application and is private by default. Until these separately validated
controls exist, **no deploy/apply**.

Retirement after a read-only test: owner verifies account/role/group IDs,
removes exact inline role policy and role in AWS (do not delete any shared
OIDC provider), removes exact Azure role assignment and only this UAMI from its
control group, and removes the corresponding GitHub environment identifiers.
The empty Azure target/control groups may only be deleted after separately
verified matching tags and absence of other resources; never use wildcard
cleanup. These are proposed steps for review, not automatically executed here.
