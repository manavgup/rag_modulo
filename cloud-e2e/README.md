# RAG Modulo Cloud E2E Acceptance Pipeline

Clean, idempotent GitHub Actions E2E pipeline for provisioning, acceptance testing, and teardown on AWS and Azure.

## Overview

This pipeline replaces the owner-gated ceremonial approach from PR #855 with a standard, automated CI/CD workflow that:

1. **Provisions** cloud VMs using run-scoped Terraform state
2. **Deploys** RAG Modulo with Docker Compose over SSH (app ports stay on loopback behind an SSH tunnel)
3. **Runs acceptance tests** in a real browser: creates IBM and RBC collections, uploads the FY2024 and FY2025 annual reports, waits for ingestion, and checks each search answer and its citations
4. **Generates an HTML evidence locker** with embedded screenshots
5. **Tears down** all resources and verifies cleanup

## Offline IaC validation (no cloud account required)

The Cloud IaC Validation workflow runs format checks, provider schema validation,
and native mocked Terraform plan tests (Terraform 1.9.0). These checks do not
initialize remote state, use OIDC, provision resources, or prove a live deployment.
For a local check, from the repository root:

```bash
for provider in aws azure; do
  (
    cd "cloud-e2e/terraform/$provider"
    terraform fmt -check -recursive
    terraform init -backend=false -input=false
    terraform validate
    terraform test
  ) || exit
done
```

Each native test explicitly mocks the provider and uses `command = plan`.
The checks verify run tags, SSH CIDR constraints, and disposable/encrypted
storage or disabled password authentication, as applicable. Provider binaries
still need to be downloaded. The actual cloud acceptance workflow below is
separate and should only run when authorized.

## OIDC Configuration

Both clouds trust the GitHub Actions OIDC subject:
```
repo:manavgup/rag_modulo:environment:rag-cloud-e2e
```

### AWS (ca-central-1)
- **Account ID:** `963649716063`
- **Role ARN:** `arn:aws:iam::963649716063:role/rag-modulo-github-e2e`
- **TFState Bucket:** `rag-modulo-tfstate-963649716063`

### Azure (canadacentral)
- **Client ID:** `a828feef-077f-4c33-8b76-183379a4c483`
- **Tenant ID:** `6b71a7df-7655-46e1-a5f0-fd3cd1c0345c`
- **Subscription ID:** `8b3465af-1607-466c-b085-1dc92c291e0c`
- **Resource Group:** `rag-modulo-e2e-rg`

## Workflow Triggers

The workflow runs on:
- **workflow_dispatch:** Manual trigger with optional skip flags
- **push:** Automatic trigger on pushes to `cursor/cloud-e2e-acceptance-*` branches when workflow or infrastructure files change

## Directory Structure

```
cloud-e2e/
├── terraform/
│   ├── aws/           # AWS Terraform modules
│   │   ├── main.tf
│   │   ├── variables.tf
│   │   ├── outputs.tf
│   │   └── cloud-init.yaml
│   └── azure/         # Azure Terraform modules
│       ├── main.tf
│       ├── variables.tf
│       ├── outputs.tf
│       └── cloud-init.yaml
├── annual-reports.json  # Report URLs, hashes, and expected facts
├── docker-compose.yml   # Stack deployed on each VM
├── scripts/
│   ├── provision.sh            # VM size selection and budget-bounded provisioning
│   ├── run-acceptance.sh       # Main acceptance test runner
│   ├── fetch-models.sh         # Pinned local Qwen models and llama.cpp runtime
│   ├── capture-screenshots.mjs # Browser-driven acceptance and screenshots
│   ├── verify-storage.py       # Docling chunk, Milvus vector, and citation checks
│   ├── generate-evidence.sh    # Per-provider evidence generator
│   ├── generate-evidence-locker.js  # HTML evidence locker generator
│   ├── capture-lifecycle.sh    # Before/after inventory for evidence locker diagram
│   ├── lifecycle-diagram.js    # Inventory parsing + inline SVG lifecycle diagram
│   └── delete-tfstate.sh       # Delete per-run state after verified-clean teardown
└── README.md
```

## Idempotent Design

- **Run-scoped Terraform state:** Each run uses a unique state key based on `github.run_id`
- **Tagged resources:** All resources are tagged with `run_id` and `ttl` for identification
- **Guaranteed cleanup:** `terraform destroy` runs in `if: always()` step
- **Verification:** Post-teardown verification checks for residual resources
- **State object cleanup:** After destroy and residual checks both pass, the per-run
  `e2e/<run_id>/terraform.tfstate` object/blob is deleted. The shared S3 bucket and Azure
  storage account/container stay in place. State is left intact when teardown or residual
  checks fail so a later cleanup can still recover from it.
- **Script:** `cloud-e2e/scripts/delete-tfstate.sh`

## Local Models

No LLM secrets are required. Each VM runs Qwen3-Embedding-0.6B (1024 dimensions) and Qwen3-1.7B
with llama.cpp on CPU. Model files are pinned by revision and verified by SHA256.
Documents are ingested with Docling, and the workflow fails unless every report has Docling chunks,
matching Milvus vectors, and a correct answer cited from that report.

## Budget

`provision.sh` picks the largest VM size the account can launch and limits the acceptance run so the
estimated spend stays within US$5 per cloud.

## Annual Reports

The acceptance tests use publisher-original annual reports (never committed to git):

| Company | Year | Pages | Size | Key Metric |
|---------|------|-------|------|------------|
| RBC | 2024 | 250 | 6.2 MB | Net Income: CAD 16,240M |
| RBC | 2025 | 246 | 13.2 MB | Net Income: CAD 20,369M |
| IBM | 2024 | 128 | 4.2 MB | Total Revenue: USD 62,753M |
| IBM | 2025 | 124 | 3.5 MB | Total Revenue: USD 67,535M |

## Evidence Locker

The pipeline generates a self-contained HTML evidence locker (`evidence-locker.html`) containing:
- Workflow run and commit references, step timings, and logs for each cloud
- Provisioning status and estimated cost for both clouds
- Cloud resource architecture diagram (inline PNG via Python Diagrams/Graphviz, with SVG inventory fallback) from Terraform inventory + teardown verification
- Docling chunk and Milvus vector counts per report
- Document verification results
- Collection creation status
- Search/RAG answers and citations for every report
- Embedded screenshots (base64-encoded)
- Teardown verification

## Usage

### Manual Run
```bash
gh workflow run cloud-e2e-acceptance.yml
```

### View Results
1. Download the `cloud-e2e-evidence-locker` artifact from the workflow run
2. Open `evidence-locker.html` in a browser

### Skip a Provider (debugging)
```bash
gh workflow run cloud-e2e-acceptance.yml -f skip_aws=true
# or
gh workflow run cloud-e2e-acceptance.yml -f skip_azure=true
```

## Differences from PR #855

This pipeline explicitly rejects the owner-gated ceremonial patterns:
- ❌ No manual SHA256 scope/plan digests
- ❌ No `source-review.json` hand-signed receipts
- ❌ No two-step manual environment approvals
- ❌ No fail-closed single-use blocks

Instead:
- ✅ Standard OIDC authentication via GitHub Actions
- ✅ Idempotent Terraform with run-scoped state
- ✅ Automatic provisioning and teardown
- ✅ Verification-based cleanup confirmation
