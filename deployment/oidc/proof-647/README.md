# Temporary pre-merge read-only proof, #647

**Do not merge these files.** This follows the measured temporary claim
workflow run [52186770794](https://github.com/manavgup/rag_modulo/actions/runs/52186770794),
exact parent `5a44d7811028a52a3ede00c3ea8c842abff2e6e0`. Measured exact
subjects are `repo:manavgup/rag_modulo:environment:rag-cloud-proof-aws`
and `repo:manavgup/rag_modulo:environment:rag-cloud-proof-azure`.
No production #855 or main changes.

## Approved read-only identity setup

The owner personally authenticates to the relevant cloud (authorized AWS
non-root admin in CloudShell or approved personal Azure Owner CloudShell).
No permanent API keys, personal credentials or MFA codes are requested
or passed to GitHub. Use exact confirmed account/subscription ID as environment
variable in the **private shell only**. Inspect default `preview` first.
Under the owner's explicit approval of these read-only identity grants only:

```bash
export APPROVED_AWS_ACCOUNT_ID='<verified personal account ID>'
bash bootstrap-aws-readonly.sh preview
# Only after reviewing the exact trust and policy above:
bash bootstrap-aws-readonly.sh apply-readonly
```

This creates only the OIDC provider if missing, and a new
`/rag-modulo/rag-oidc-proof-647-readonly` role with the measured exact proof
subject and AWS audience. The inline policy explicitly denies all except
caller identity, EC2 instance-type offerings in ca-central-1, one exact
regional quota ARN, and Free Tier GetAccountPlanState in the official
us-east-1 endpoint. It denies the latter two services outside their intended
regions, and denies other quota resources. No IAM administration/compute actions,
PassRole, account upgrade, or create/modify/delete cloud resources by the role.
The temporary session requested by the workflow is only 900 seconds.
No permanent keys or state storage. Inspect the persisted exact trust and
policy and no attached other grants. An existing role collision fails closed.

[AWS Free Tier Authorization Reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_freetier.html)
and [official Free Tier us-east-1 endpoint](https://docs.aws.amazon.com/general/latest/gr/billing.html).
AWS documents specific eligible Free account instance types, and the chosen
m6a 8/16 vCPU proof sizes are not listed. Read the actual
[account plan state](https://docs.aws.amazon.com/cli/latest/reference/freetier/get-account-plan-state.html).
If FREE, stop; **never upgrade automatically**. A PAID state, offered SKU
and total quota are not purchase approval or evidence of free quota headroom.

```bash
export APPROVED_SUBSCRIPTION_ID='<verified personal subscription ID>'
bash bootstrap-azure-readonly.sh preview
# Only after reviewing the exact trust and scope above:
bash bootstrap-azure-readonly.sh apply-readonly
```

This creates only two new Canada Central empty groups (control and disposable
target) and a UAMI in the control group with exact measured federated credential.
If required Microsoft.ManagedIdentity namespace is not registered, stop for
separate approval. Reader only at `rag-ephemeral-oidc647`, not the control
group and not the subscription. The control group contains only this UAMI;
the disposable target group starts empty. No Contributor, account-wide read,
role-assignment, VM, disk, network or compute quota privileges are granted.
The script verifies the actual group, identity, federation and single Reader
role. New name collision fails closed.

The owner separately checks actual Azure regional/family quota and SKU
restrictions via the already authenticated CloudShell; these reads are not granted
to the workload identity. For example, in the verified personal subscription:

```bash
az vm list-skus --location canadacentral --resource-type virtualMachines \
  --size Standard_D16as_v5 --all --query "[?name=='Standard_D16as_v5'].{name:name,restrictions:restrictions}" -o json
az vm list-usage --location canadacentral --query "[?name.value=='cores'||name.value=='standardDASv5Family'].{name:name.value,current:currentValue,limit:limit}" -o table
```

Confirm both regional and family remaining headroom are at least 16 and the
desired SKU has no restriction. No quota requests or provider registrations
are made here. This is eligibility, not live availability.

## Proof workflow publication and approval sequence

After owner confirms both exact scoped roles, use the corresponding protected
temporary environments only: `rag-cloud-proof-aws`, `rag-cloud-proof-azure`.
Maintain exact branch only `proof/cloud-oidc-e2e-647` (no tags), owner required
reviewer and no admin bypass. Do not change the main-only smoke environments.
Set only the following **non-credential identifiers** as encrypted environment
secrets (to mask private account metadata in public logs):

* AWS: `AWS_ACCOUNT_ID`, `AWS_ROLE_ARN` exact proof role.
* Azure: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`,
  `AZURE_TARGET_RESOURCE_GROUP` exact proof group.

No access keys/client secret. Independently verify no fallback repository
or org values with these names. Retain actual Azure Reader assignment ID privately.

Create the reviewed commit object without moving the proof branch. Verify exact
parent `5a44d781...`, tree, only six new read-only proof files and exact blob
hashes. Set protected environment variable `RAG_CLOUD_PROOF_EXPECTED_SHA` to
actual reviewed remote commit SHA in both environments; no repository-wide variable.
After review, non-force update proof branch from exact measured proof parent.
Owner examines exact run commit/workflow and approves each proof environment.
The workflow gates context and owner-reviewed commit before requesting any token,
then verifies actual claim equals earlier measured proof exact subject. No untrusted
PR event or automatic deployment. OIDC login exchanges through pinned actions,
followed by only the scoped read-only calls. AWS account plan FREE or inadequate
quota makes readiness fail after reporting verified authentication. Azure actual
Reader proof uses #855's exact reader and checks the empty disposable group.
No workload provider credentials are printed.

## Cleanup and future deploy plan

No Terraform state or plan is produced by this proof. After read-only evidence
collection, owner reviews and revokes only the temporary identities:
* AWS: confirm account and exact role path, verify inline policy/dedicated role,
  remove inline policy and role (no other policies). Do not delete a shared OIDC
  provider or affect account plan. An independent owner inventory/STS check
  must verify the role no longer exists. Previously issued 900s credentials
  expire; do not rely only on token expiry to revoke access.
* Azure: confirm exact personal subscription and retained Reader assignment ID;
  verify its principal and exact target RG scope, remove only that assignment,
  delete the proof-specific federated credential and UAMI. Independently
  verify both groups are empty and tagged as this run before any separately
  approved exact-group deletion; no wildcard deletion or cleanup of unrelated
  groups. Verify the role/federation and UAMI are absent.
* GitHub: remove only proof-environment identifier secrets, expected-SHA
  variable and temporary branch/environment after the owner reviews the
  evidence and approves cleanup. Production environment remains untouched.

Future actual deployment requires separately reviewed and independently
approved exact distinct deploy/cleanup identities, limited permissions and
run metadata. Never escalate the read-only roles. Tie AWS write permissions
to Canada Central, approved instances/AMI/disks/run tags and exact cleanup
role. Azure write scope only exact newly approved run RG, no subscription
Contributor/Owner. Use private encrypted durable state outside the run,
approval of the exact immutable plan and budget/TTL, and independent teardown
on cancellation. No raw state/plan/secrets in public artifacts and no publicly
accessible application. Verify absence of all compute/disk/network resources,
not just VM shutdown. No live apply or spend authorized by this workflow.
