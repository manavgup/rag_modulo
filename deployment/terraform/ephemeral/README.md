# Ephemeral AWS and Azure portability test roots

Cloud lane of #647, separate from environment/CI recovery #806. The two
standalone Terraform roots reuse the saved prototypes and share the existing
application's Docker Compose, lockfiles and readiness checks. No production
change, cloud account login, provision, deployment or spend is part of this PR.

| | [AWS](aws/README.md) | [Azure](azure/README.md) |
| --- | --- | --- |
| Region | Canada Central | Canada Central |
| Default VM | m6a.2xlarge | Standard_D8as_v5 |
| Default CPU / RAM | 8 x86-64 / 32 GiB | 8 x86-64 / 32 GiB |
| Optional fast VM | m6a.4xlarge (16 x86-64 / 64 GiB) | Standard_D16as_v5 (16 x86-64 / 64 GiB) |
| Default disposable disk | 150 GiB gp3 | 150 GiB Standard SSD |
| Illustrative default USD base per hour (2026-12-27) | $0.408 | ~$0.418 |
| Illustrative fast USD base per hour (2026-12-27) | ~$0.793 | ~$0.802 |
| Expiry backstop | Guest timer + one-shot termination | Scheduled VM shutdown (not deletion) |

About US$2.50 for three hours **across both default VMs**, or US$2.40 for
three hours on **one fast VM**, before variable transfer/IO, account-specific
charges and tax. Start with one provider; the proposed US$5 per-provider test
budget is not approved yet and not an enforced dollar cap. Reprice, verify
subscriber-specific quota/capacity and obtain explicit approval before any
paid operation. Stopping compute is not proof of zero remaining cost.
The 16-vCPU option provides headroom, not a proven inference speedup: current
proof-only Qwen/llama.cpp services cap threads at 2; measure before tuning.

## Validate without cloud credentials

Use Terraform 1.11.4 (the CLI used for these roots). From this directory:

```bash
for provider in aws azure; do
  terraform -chdir="$provider" fmt -check -recursive || exit 1
  terraform -chdir="$provider" init -backend=false -input=false -lockfile=readonly || exit 1
  terraform -chdir="$provider" validate || exit 1
  expiry="$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))')"
  terraform -chdir="$provider" test -var="expires_at=$expiry" || exit 1
done
python3 -m unittest discover -s aws/tests -p test_verify_cleanup.py -v || exit 1
python3 -m unittest discover -s azure/tests -p test_verify_cleanup.py -v || exit 1
```

Only mock-provider plan tests are checked in; `init` downloads signed providers,
`validate` loads their schemas, and `test` exercises provider-schema-backed mock
plans, not live provider APIs. The dedicated CI workflow performs those checks
without cloud credentials or apply steps. If local provider IPC is unavailable,
`python3 run_providerless_checks.py aws` and `... azure` reuse the exact input
and lease checks in a built-in-only Terraform harness. This is narrower evidence,
not a replacement for provider-backed validation or a real plan.

## Common approved-run contract (operator runbook; not automatic deployment)

1. Use a fresh isolated personal test account/subscription, a unique run ID
   (6–24 lowercase alphanumeric/hyphen characters), operator-controlled SSH
   public key, precise operator IPv4 /32, a pinned verified regional Ubuntu
   image and an expiry 30 minutes to 3 hours from plan. AWS requires `account_id`
   and Azure `subscription_id`; neither contains credentials. Reconfirm current
   prices and quota. Keep all state/plan/inputs in a private disposable scratch
   folder (0700, umask 077) outside Git. Never put secrets in user-data or state.
2. Review a fresh real Terraform plan for exactly one VM and its isolated,
   disposable network/disk/expiry resources. Establish independent cleanup
   triggered by the approved expiry before starting either apply; it must work
   if the operator session dies or an apply fails. Approval is required for the
   final plan, account and budget. Do not apply an expired saved plan.
3. After an expressly approved apply, verify provider-native expiry mechanism,
   identity and SSH host key through the provider management plane. The outputs
   `public_ip`, `ssh_user`, `instance_id` and `expires_at` are common to both.
   Don't expose application/database ports in the cloud firewall. Use only SSH
   tunnels for operator inspection.
4. On each disposable VM use the same reviewed exact Git SHA and architecture,
   approved pinned Docker Engine/Compose/toolchain and the repository's current
   CPU lock. Verify installed tool versions and source revision; no mutable
   `latest` application image. Reuse `scripts/preflight.sh` and the canonical
   repository Compose/startup entry points, not a second cloud-specific app.
   `make local-dev-infra` invokes `scripts/check-dev-infra.py --start`; its
   success proves authenticated SQL, S3, Milvus and MLflow read-only readiness.
   Use `python3 scripts/check-dev-infra.py --check` for subsequent readiness,
   and exercise backend/frontend API/HTML health with the same synthetic
   fixtures on both VMs. App smoke, writes/persistence and RAG quality are
   distinct from VM boot. Keep test-only auth bypass and default local service
   credentials entirely behind network isolation; no production data or keys.
   An exact deployed application bootstrap and live end-to-end execution are
   **not implemented or verified by these VM roots**.
5. On success, failure, timeout or partial apply, destroy the exact run's stack,
   then use provider cleanup verification (see the per-provider runbook). Verify
   the account and exact recorded resource IDs/group and all leftover billable
   disk/IP resources. An expired, stopped or inaccessible VM is **not** proof
   of deletion. Report cleanup failure honestly and retain evidence until the
   approved operator/independent controller completes cleanup. No cloud runs
   should start without that controller.
