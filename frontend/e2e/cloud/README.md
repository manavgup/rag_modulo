# Private two-cloud annual-report acceptance (#647)

This is a **provider-neutral, operator-run test**, not provisioning, cloud access,
a production deployment or a successful RAG claim. Use the same reviewed product
commit, container/image and pinned model asset digests on one approved temporary
private AWS VM and one Azure VM. #833 owns IaC; #855 owns main-only GitHub OIDC
claims and read-only preflight. Neither live state/roles nor application auth are
created by this harness. Do not merge or change those PRs as a consequence of this
harness's offline test results. A pre-merge proof deployment can use an independently
reviewed exact integrated snapshot and a dedicated temporary proof identity, not a
relaxed main environment or an untrusted PR trigger.

## What must be observed on **each** provider

| Private collection | Full original report | Physical pages | Year-specific fact (millions) |
|---|---|---:|---|
| RBC | RBC FY2024 | 250 | CAD 16,240 reported net income |
| RBC | RBC FY2025 | 246 | CAD 20,369 reported net income |
| IBM | IBM FY2024 | 128 | USD 62,753 total revenue |
| IBM | IBM FY2025 | 124 | USD 67,535 total revenue |

All 748 original pages, no extracts. `annual-reports.json` pins issuer URLs,
exact SHA256 and byte counts plus actual fact-bearing physical page sets. The
IBM 2024 complete source was independently downloaded and verified on the
[credential-free hosted preflight](https://github.com/manavgup/rag_modulo/actions/runs/52185847263/job/161373840130);
IBM 2025 on [the previous issuer/source proof](https://github.com/manavgup/rag_modulo/actions/runs/52174197417/job/161336173998).
The initial non-full IBM 2024 source was correctly rejected. No PDFs are stored
in the repository or CI artifacts. The source pins must not be silently changed
if an issuer replaces a PDF.

- Two separate real private collections, two full reports each, immutable upload
  bytes independently verified in actual application storage.
- Actual Docling processing with fallback disabled, private Qwen3-Embedding-0.6B
  (1024 dimensions), persisted vectors and real Qwen3-1.7B answer generation.
- Real browser screenshots and HTTP statuses, per-file nonzero (>1) chunk count
  matching the independently read, uncapped actual Milvus rows. Every stored vector
  must be finite, non-zero and 1024-dimensional. No foreign document rows.
- Four fresh conversations asking year-specific known-answer questions, plus two
  cross-collection abstention controls. Exact citation document id, chunk id and
  original physical page must resolve to the actual stored quotation on the
  original report page. A generated answer or a UI placeholder alone is not a pass.
- Private evidence with actual provider identity/instance inventory, product/image
  IDs, runtime resource telemetry, authenticated service probes, model logs,
  screenshots and storage verification. No credentials, login state, full report
  PDFs or tokens in evidence artifacts. Record actual observed results even on failure.
- Verified provider teardown: no test VM, attached disk/IP, scheduler or any other
  unexpected billable resources. Independent expiry cleanup must be in place
  **before** apply; no merely stopping a VM. Do not claim dual-cloud success until
  both actual runs and both independent teardown verifications pass.

## Before any real run (separate approval)

The existing #833 operator contract must verify account/subscription, exact
region/VM capacity and budget/TTL, a private state backend, and a separate expiry
cleanup controller. Obtain owner-reviewed short-lived provisioning permissions;
#855 read-only identities must not be reused as deploy identities. Do not expose
app, databases or model endpoints. Only private loopback/authorized operator SSH
tunnel; public PDF/model sources only. Any optional private owner UI access is
a separate reviewed transport and must not change the loopback test origin,
public ingress restrictions or application authentication. Reuse the existing private-staging Compose
and functional readiness implementation for the exact reviewed product snapshot,
not stale production Dockerfiles or the old mock-auth proof Compose. Capture
actual `git rev-parse HEAD`, image IDs/digests and model hashes the same way on both
providers before this test. The product snapshot must integrate the independently
reviewed fixes for actual ingestion, local embeddings, generation and citations.

**Application authentication is separate from GitHub workload OIDC.** Configure
an approved actual OIDC issuer/client for a disposable test account and private
loopback callback. No real company credentials. For a local test issuer, use a
real pinned OIDC service with signed tokens, not a JWT forge or mock user. The
operator must demonstrate a genuine successful app login first and configure the
normal authenticated local model provider/model in the disposable database. Keep
`SKIP_AUTH`, `TESTING`, `DEVELOPMENT_MODE`, `E2E_MODE` false and
`RAG_SMOKE_FIXTURE=0`. Do not run if actual account login or protected-endpoint
negative controls fail.

## Run the same harness on AWS and Azure

Perform these on the approved disposable VM from the reviewed harness checkout,
after the existing private stack is running. `node`, locked frontend Playwright,
`curl`, `pdfinfo` and `pdftotext` must be installed. The backend already owns the
locked PyMuPDF/Milvus dependencies. Do not relax TLS, endpoint, source or auth
checks to get green.

```bash
# Sources-only; no app, cloud API or credentials touched. Downloads are verified
# before use. Re-running with existing files verifies rather than replacing them.
mkdir -m 700 "$PRIVATE_RUN_DIR/reports" "$PRIVATE_RUN_DIR/evidence"
export RAG_CLOUD_REPORT_DIR="$PRIVATE_RUN_DIR/reports"
node frontend/e2e/cloud/annual-acceptance.cjs fetch-sources
node frontend/e2e/cloud/annual-acceptance.cjs verify-sources
```

Provision the app-only Playwright storage-state file from the **genuinely
successful disposable test-user login** in a dedicated private browser context.
Keep only that app origin and its actual `access_token` in localStorage, with
mode 0600. No credentials or storage state copied into repo or evidence. Prepare
an owner-only separate JSON file containing the actual repository test credential
negative control and an actual previously-issued expired app session control:
`[{"kind":"known_test_credential","token":"..."},{"kind":"expired_session","token":"..."}]`.
Use only disposable local test account tokens; never print these values. The
runner also independently checks anonymous and invalidly signed protected reads
before permitting collection mutation, and verifies real `/api/auth/userinfo`.

```bash
# Set variables from the verified run and private operator login context (never
# from other people's data). The deadline in milliseconds is absolute, strictly
# before the separately approved lease expiry with time reserved for teardown.
export RAG_CLOUD_PROVIDER=aws  # separate invocation azure
export RAG_CLOUD_PRODUCT_SHA="$VERIFIED_DEPLOYED_PRODUCT_SHA"  # actual product, not harness checkout
export RAG_CLOUD_UI_ORIGIN=http://localhost:3000
export RAG_CLOUD_EVIDENCE_DIR="$PRIVATE_RUN_DIR/evidence"
# RAG_CLOUD_STORAGE_STATE, RAG_CLOUD_NEGATIVE_TOKENS_FILE,
# RAG_CLOUD_TEST_USER_EMAIL, RAG_CLOUD_TEST_DEADLINE_EPOCH_MS must be supplied
# by approved operator private config; no printed tokens.
node frontend/e2e/cloud/annual-acceptance.cjs run
```

The browser output is deliberately `BROWSER_PASS_STORAGE_VERIFICATION_REQUIRED`,
not a success for cloud acceptance. Run the independent checker **inside the
actual staging backend container**, selecting only the exact disposable Compose
project and private env/overlay that the deployment created. Using the same
operator-verified `compose` command array as the deployment runbook:

```bash
set -o pipefail
"${compose[@]}" exec -T backend python -c \
  "$(cat frontend/e2e/cloud/verify-stored-reports.py)" \
  "$(cat frontend/e2e/cloud/annual-reports.json)" \
  < "$RAG_CLOUD_EVIDENCE_DIR/browser-results.json" \
  | tee "$RAG_CLOUD_EVIDENCE_DIR/independent-storage-summary.log"
```

The checker uses an actual PostgreSQL read-only transaction and actual
uncapped Milvus query iterator, requires the exact source hash/physical pages of
the uploaded files and validates each actual cited chunk/quote against its source.
No mutation, no model generation and no token logging. Output
`STORAGE_AND_CITATION_PASS_TEARDOWN_REQUIRED` remains incomplete until the provider
inventory and independently verified teardown are complete. On a red stage,
retain private evidence and exit; do not retry against the same dirty stack or
change the assertions to accommodate wrong answer/page/metadata. Upload only
sanitized, bounded evidence via the approved private evidence channel. No public
CI artifacts containing login state, report bytes, actual account IDs or raw
credential-bearing logs.

## Offline verification

```bash
node --test frontend/e2e/cloud/annual-acceptance.test.cjs
PYTHONDONTWRITEBYTECODE=1 python frontend/e2e/cloud/test_verify_stored_reports.py
```

Offline controls exercise the exact validator functions (including deliberate
malformed input, wrong collection/document/year/page, zero chunks, invalid
vectors/quotes and authentication denial rules). They do **not** establish actual
service behavior, successful login, cloud capacity, provider allocation, runtime
citations, performance, or teardown. Only the two live verified runs establish
acceptance.
