# Code-only disposable cloud acceptance

These provider-specific Terraform and GitHub Actions entrypoints exercise the
same application acceptance contract on AWS and Azure. This is temporary test
infrastructure, not a production deployment. The app is cloud-agnostic.

* Plan and apply jobs require an actual protected, exact proof-branch workflow
  context, measured OIDC claims, separately approved immutable scope,
  exact Terraform binary plan hash, private state, and pre-armed independent
  cleanup. A default repository clone has no approved inputs and cannot
  authenticate to cloud.
* The owner-only provider bootstrap and retirement commands are themselves
  code, with scope/approval digests and strict inventory verification. They
  establish federation and cleanup controls and do not manually upload the
  application. The guest retrieves a content-addressed payload generated
  entirely from Git in CI; provider credentials are temporary and scoped.
* No app/SSH ingress or public evidence artifacts. The real test browser runs
  with the app inside the disposable VM. Use independently authorized read
  access to export sanitized receipt, actual screenshots and bounded results
  privately, then retire the controls.
* All four annual reports must be full original publisher files, at least
  two documents in each of two separate collections (IBM/RBC, FY2024/2025),
  with >1 chunk/file, 1024-dimensional local embeddings, year-specific
  answers, valid stored citations, and cross-collection abstention. The
  actual independent Milvus and stored-document checks are mandatory.
* Provisioning is deliberately single-use and fail-closed: repeated or
  changed plans, stale scopes, unknown existing inventory and overlapping
  runs are rejected rather than adopted or overwritten. The approved
  destroy path verifies the exact owned scope. Independent scheduled
  cleanup remains armed even after workflow cancellation/failure.
  For a subsequent attempt, verify absence of prior target and control
  resources, create a fresh bounded scope, and review its new plan. This
  avoids duplicate infrastructure or extending the original lease.

## Reviewed source inputs

Fill `source-refs.json` from `source-refs.example.json` with exact approved
product, build/proof and harness commit/tree pairs. Public mode accepts only
commits reachable from reviewed main by default. For pre-merge proof only,
an independently reviewed public-safe draft may instead use separately protected
`private-artifact-product`, `private-artifact-proof`, and
`private-artifact-harness` branches at their exact approved commit/tree pairs.
The owner-approved raw receipt must explicitly add
`"source_mode":"REVIEWED_DRAFT_PROOF_ONLY"` and
`"history_review":"APPROVED_PUBLIC_SAFE"`; all reachable Git history entering
the bundle must be reviewed public-safe, not just the tips. The protected
provider proof workflow verifies live GitHub branch protection and exact heads,
plus the existing environment, identity, scope and plan gates. No main or
production workflow can use this mode. Never use public mode for confidential
source changes; the separately approved private repository mode remains
unchanged. This is not a substitute for a security review or owner approval.
The harness commit must include the
full-year acceptance implementation, and the build/proof commit must contain
the pinned local generation/embedding build assets. Never use raw local files
or untracked secrets to construct the payload.

An actual owner-reviewed `source-review.json` has precisely the following
keys, with the exact same manifest and correct visibility flag:

```json
{"decision":"APPROVED_REVIEWED_SOURCE_ONLY","security_review":"APPROVED","source_refs":{"product":{},"proof":{},"harness":{}},"public_safe":true}
```

This example is intentionally incomplete and is not an approval. Publish the
real receipt only after the exact source is approved. Supply the SHA256 of
the immutable raw Git blob, not reformatted JSON.

See [AWS runbook](aws/README.md) and [Azure runbook](azure/README.md) for
separate real provider setup, plan and retirement. The validation workflow is
credential-free and cannot create a VM; it tests the safety contracts and
validates both Terraform schemas. Actual cloud success requires the provider
proof jobs, genuine screenshot evidence, and target/control absence.
