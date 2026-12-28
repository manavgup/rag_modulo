# AWS disposable RAG acceptance pipeline

The GitHub Actions workflow builds an immutable payload from exact approved Git
commits, creates a reviewed Terraform plan, applies only a matching saved plan,
runs the actual annual-report UI and independent storage acceptance inside a
private temporary VM, and destroys the approved compute/network resources. It is
unconfigured by default. No manual app-package uploads, public evidence
artifacts, static cloud credentials, SSH or public application endpoints.

## Protected inputs and setup

1. Verify the personal account is PAID and ACTIVE, exact Canonical Ubuntu 24.04
   image and root snapshot, current 16-vCPU regional quota and instance offering,
   and a lease of at most three hours. Review pricing before approval; the
   scope validator requires an estimate no greater than US$5. The estimate is
   not a billing cap. Do not upgrade an account from this pipeline.
2. Check the account-global GitHub identity provider with
   `python3 proof-pipeline/aws/oidc_provider.py --account "$APPROVED_AWS_ACCOUNT_ID"`.
   If absent, its create-only mode needs separate explicit matching desired-state
   approval `APPROVED GITHUB OIDC CREATE <digest>` and a fresh private receipt:
   `python3 proof-pipeline/aws/oidc_provider.py --account "$APPROVED_AWS_ACCOUNT_ID" --execute-owner-approved-create --receipt owner-oidc.private.json`.
   An existing compatible provider is reused unchanged; incompatible providers
   stop the bootstrap. The account-global shared trust anchor is not a
   disposable resource and this pipeline never deletes it. [AWS provider
   documentation](https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_providers_create_oidc.html).
   Create the separately approved exact environment
   `rag-cloud-codeonly-aws-647` with one required owner reviewer, exactly
   `proof/code-only-aws-647`, no tag rules or administrator bypass. Verify
   the actual GitHub OIDC subject and required-reviewer protection. Private
   repositories must support and enforce the same protection; never weaken it.
3. Use the owner-authorized administrator's temporary session and
   `bash proof-pipeline/aws/bootstrap-control.sh preview`. Set its named
   approved account/image/snapshot, absolute expiry, measured subject and
   repository ID environment inputs from the reviewed real scope. It prints
   the exact proposed control digest;
   `create-control` requires the explicit matching approval string
   `APPROVED code647aws CONTROL <digest>`. Execute the exact same code with
   `OWNER_CONTROL_APPROVAL="APPROVED code647aws CONTROL <digest>" bash proof-pipeline/aws/bootstrap-control.sh create-control`.
   It creates only the dedicated private
   S3 transport/state, scoped roles, instance profile, controller Lambda and
   two independent scheduled cleanup invocations, no EC2 VM. Existing names or
   unexpected inventory stop provisioning instead of overwriting resources.
4. Fill the protected environment secret `AWS_SCOPE_JSON` using
   `scope.example.json` (identifiers/configuration only). Configure the exact
   canonical scope digest `AWS_APPROVED_SCOPE_SHA256`, masked identifier
   secrets `AWS_ACCOUNT_ID` and `AWS_DEPLOY_ROLE_ARN`. Use the exact committed
   `proof-pipeline/source-refs.json` and owner-reviewed
   `proof-pipeline/source-review.json` from the common guide, including SHA256
   of the exact raw Git blob. Public source must be reachable from reviewed main unless the independently
   approved, protected draft-proof mode in the common guide is satisfied.
5. The first protected job validates actual GitHub claims and the scope,
   generates the CI payload, saves its plan privately and prints the exact
   digest; it does not create a VM. Independently review this plan, then set
   `AWS_APPROVED_PLAN_SHA256` and approve the apply job. It verifies the same
   scope, saved plan and active cleanup controller before creating resources.
   No retries of a prior run or mismatched commit, scope or plan are allowed.
   The single protected proof-branch push triggers the plan job, then the
   separately approved apply/test/cleanup job; the durable state digest must
   still match the reviewed baseline before apply.

## Cleanup and evidence

Terraform destroy executes in a finally block after any apply attempt. The
independent controller has two pre-armed cleanup schedules, and the VM has
native expiration and a local timer as additional safeguards. New creates are
denied thirty minutes before lease expiry. Cleanup fails closed on unexpected
resources; it never deletes unrelated inventory. The private evidence object
contains actual whitelisted screenshots and bounded, sanitized results only.
Retrieve it through separately authorized read-only access and verify hashes
before constructing an evidence locker. Use `retire_control.py` to preview or,
with explicit matching `APPROVED code647aws RETIRE <scope_sha256>`, retire the
remaining exact dedicated guard/identity/state resources after exporting
evidence. Execute with the same reviewed AWS_SCOPE_JSON and scope digest plus
`OWNER_RETIRE_APPROVAL="APPROVED code647aws RETIRE <scope_sha256>" python3 proof-pipeline/aws/retire_control.py --execute-owner-approved --exported-evidence /private/path/evidence.tar.gz --exported-evidence-sha256 <hash>`.
A fully retired run rechecks actual exact names and target inventory and
performs no writes. A partial AWS control retirement needs exact residual
review; do not rerun creation against a partial inventory. Independent
resource-absence and billing verification are required.

The included fixture/contract tests and Terraform validation do not constitute a
live deployment. A completed proof requires actual guest evidence and confirmed
cloud teardown; a missing result remains red.
