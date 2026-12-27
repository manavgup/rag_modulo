# Temporary, non-production, pre-merge OIDC claim proof (#647)

This branch-only proof exists because GitHub requires a `workflow_dispatch`
workflow to be present in the default branch:

* [Manual workflow dispatch prerequisite](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
* [Event/ref workflow lookup](https://docs.github.com/en/actions/concepts/workflows-and-actions/workflows)
* [Protected GitHub environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments)

The production implementation in PR #855 is **unchanged**. The exact #855
token-reading function is used against a newly issued GitHub token. The
temporary adapter checks the real subject, branch, push event, repo/owner
IDs, workflow file, commit and run ID; it also verifies the original #855
production verifier rejects that actual non-main token. This proves real
OIDC claim retrieval and proof-environment identity, not production
`rag-cloud-smoke-*` claims or AWS/Azure authentication. No normalization of
the token or simulated claim is presented as a production claim.

## Authorized sequence (do not execute without owner approval)

1. Review the exact four added files and ensure parent is the exact #855
   commit `330dba480fc60446bfc991aa1ed2afab2eb76941`. No #855 or main edits.
2. In the canonical repository create two empty environments
   `rag-cloud-proof-aws` and `rag-cloud-proof-azure`, with owner-required
   approval, no admin bypass, exact branch only
   `proof/cloud-oidc-e2e-647`, zero tags, and no credentials, identifiers or
   federation principals attached. Do not alter the existing main-only
   smoke environments. Verify protections and check the missing environment
   variable below is not accidentally inherited from a repo/org variable.
3. Create the reviewed proof commit object without moving any ref. Obtain
   its exact remote commit SHA, verify its parent, path-only diff and blobs
   independently against this review. GitHub commits created through an API
   may have different author/time metadata from a local commit; do not
   confuse the local SHA with the actual remote SHA. Set the environment
   variable `RAG_CLOUD_PROOF_EXPECTED_SHA` to the actual reviewed remote
   SHA in **both** protected environments, verify its value separately.
   This is just a public commit hash, not a secret. A Git commit cannot
   embed its own final SHA in itself.
4. Verify the proof branch is absent (or is exactly at #855 head).
   Create that branch at the exact #855 commit if absent. Verify the head.
   Then perform a non-force ref update from that exact head to the reviewed
   proof commit. The workflow is present only in the new proof commit,
   filtered to a push updating this exact branch and workflow path. The
   one-shot guard checks the push before/after and rejects ref creation,
   forced updates, deletion, reruns or other refs/events. A connector-backed
   remote branch push is viable (the existing actual IBM/RBC proof run
   52175522497 was retrieved for the exact head with event=push); verify the
   actual new proof run is present, not merely a successful ref write.
5. Owner reviews the waiting run's exact head, proof diff and environment
   names before approving each environment. The job verifies the approved
   SHA before checkout/token request, exact parent, unchanged original
   #855 four blobs, only the four reviewed proof files.
6. Both jobs obtain a GitHub token for their intended audience and inspect
   actual claims. The unmodified #855 code must reject non-main proof claims.
   Capture the two actual public subjects and exact run/commit/workflow;
   never output JWT, raw authorization header or credentials. If no actual
   run/claims or mismatched claim, stop; do not guess or broaden trust.
7. No cloud login or deployment is performed here. Stop. A subsequent
   separately reviewed proof deployment commit must use independently
   pinned exact commit/diff and distinct proof-only identities, exact
   measured proof-subject trust, scoped policy, approved budget/TTL and
   verified independent teardown. Do not grant production smoke identity
   trust to these branch subjects, or reuse a read-only role for deployment.
   No role creation, secret setting or apply is authorized by this file.
8. On completion of any separately approved E2E test, revoke/remove exact
   proof-only identities and federation, verify zero test resources and
   credentials, remove only temporary environments and proof branch after
   the owner verifies evidence. Production identities are unaffected.

The future provider authenticates cryptographically and validates trust.
The temporary Python proof only inspects claims from GitHub's trusted HTTPS
endpoint. GitHub environment protection and owner review of the exact
approved commit are essential: a cloud standard environment subject includes
the environment rather than the ref. Do not grant cloud trust until the
protections are verified, actual proof claim is known, and the owner has
approved the exact bounded cloud role separately.
