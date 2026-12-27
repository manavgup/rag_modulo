# AWS ephemeral RAG Modulo verification

**Not deployed, no cloud charges.** Reuses the saved, reconstructed offline
prototype, originally prepared on main 1408181f651d9ac1a3c0c99e9f23e0e823bf7701.
See the [shared runbook](../README.md) for validation and application parity.
The recovered 5.100.0 provider pin failed actual schema validation because it
lacks the schedule self-deletion argument. The replacement pin is documented
in the [6.14.1 provider registry schema](https://registry.terraform.io/providers/hashicorp/aws/6.14.1/docs/resources/scheduler_schedule).
No change to existing IBM infrastructure, application or production deployment.

## Infrastructure and cost

One on-demand m6a.2xlarge (8 x86-64 vCPU, 32 GiB) by default, or optional
m6a.4xlarge (16 x86-64 vCPU, 64 GiB) in Canada Central
(ca-central-1), 150 GiB encrypted-delete-on-termination gp3 disk, dedicated
VPC/subnet/Internet gateway and dynamic public IPv4 (no EIP or NAT gateway).
One operator /32 SSH rule, no publicly exposed application or database ports.
Use SSH tunnels. Exact immutable Canonical Ubuntu Server 24.04 x86-64 AMI
required and checked against owner, OS name, architecture, virtualization and
root device. IMDSv2 required. No guest cloud role or private key material.

Official [AWS regional price list, version 20261224172308](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/20261224172308/ca-central-1/index.csv)
quotes Linux m6a.2xlarge SKU E4ZG4BRPSQE5WHPZ at US$0.3852/h and gp3
SKU DQ3VBGBXYAYM4JS5 at US$0.088/GB-month. [Public IPv4](https://aws.amazon.com/vpc/pricing/)
is US$0.005/h. At 150 GiB, estimated **US$0.408/h, US$0.82/2h or
US$1.23/3h**, excluding tax, extra egress, quota/availability and any
account-specific pricing. The 16/64 m6a.4xlarge (SKU 2U9DRSGJ77K8SZFJ)
was rechecked at US$0.7704/h compute; with the same disk/IP, about
US$0.793/h or US$2.38/3h base. Reconfirm prices before real launch.

Lightsail costs less per hour but its general-purpose
[32 GB plan](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html)
bundles 640 GB with US$164 monthly cap and
[40% sustainable CPU baseline](https://docs.aws.amazon.com/lightsail/latest/userguide/baseline-cpu-performance.html).
EC2 allows exact disk size, more predictable capacity, and the /32 rule
in place before launch. Stopped EC2 retains disk charges; Lightsail charges
until deletion. **Destroy, don't merely stop.**

## Safety and lease

Unique run id and tags Project=rag-modulo, Purpose=ephemeral-test, RunId,
ExpiresAt. Future UTC expiration at most 3h from plan; stale saved plan
rejected before creating instance. No private keys, credentials, app secrets
or RAG data in variables, logs, state or user-data. Isolated local state:
no remote state, no committed state or saved plans. No persistent staging,
NAT, database services, load balancer, snapshots or reserved capacity.

Two independent expiry backstops: guest systemd timer powers off EC2
(instance-initiated poweroff terminates it) and one-time EventBridge Scheduler
universal terminateInstances target to exact instance ID; role trusts only
this run's schedule group/account and authorizes exact instance ARN. Schedule
auto-deletes, guest root disk delete-on-termination. An external common
runner must establish cleanup trap before apply, destroy on success/failure/
timeout and verify cleanup, even if SSH/cloud-init fails. Neither expiry
mechanism is a guaranteed dollar cap: partial apply may fail before the
schedule exists, API failures or propagation can delay termination. An
independent external expiry check is still required even if runner dies.

## Prerequisites for a future expressly authorized run

- Personal AWS sandbox account authorized by owner, temporary CLI credential
  role, 8 or 16 standard on-demand vCPU quota (selected VM), m6a availability
  in ca-central-1.
  No corporate account, production data or prior deployments.
- Generate operator-controlled SSH key, supply only public key and approved
  source egress /32. Never commit credentials. Use verified SSH host key
  (never disable host checking).
- Narrow role or isolated sandbox with requested region, approved type,
  AMI/size/TTL and creation/tag/deletion conditions limited to this run.
  EC2 Describe APIs as needed; create/delete only run VPC/subnet/route/gateway/
  SG/rules/key/instance/root volume. Scheduler create/read/delete only this
  group's schedule; IAM create/get/delete only exact expiry role/inline
  policy; PassRole only to scheduler.amazonaws.com for that role. Read-only
  tagged inventory for teardown verification. Simulate/review operator IAM
  before granting; some Describe APIs need Resource="*". No app IAM role.
- Pin Canonical official Ubuntu AMI ID. Authorized operator may read SSM
  /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id
  using their own account and region, capture actual ID, verify metadata
  against [Canonical documentation](https://documentation.ubuntu.com/_/downloads/aws/en/latest/pdf/#page=13).
- Parent common runner provides same exact source commit/image digest,
  pinned Docker and Compose, synthetic fixture, app and real smoke contract
  as Azure, via verified SSH. Temporary secrets (if truly necessary) are
  handled separately, not Terraform; redact logs and remove on teardown.
- Explicit final spend approval (few dollars, 2–3h default), account,
  expiry, reviewed plan. No apply until owner authorizes.

## Operator sequence after approval only

1. Copy this standalone module into a new unique private per-run directory,
   use pinned Terraform 1.11.4 and signed AWS provider 6.14.1 lockfile.
   Build local-only run.tfvars.json with account_id (the explicit approved personal sandbox), run_id, admin_ssh_public_key,
   ssh_source_cidr, ubuntu_ami_id and expires_at; region/disk/instance defaults
   as above. Keep local state and plans untracked.
2. Run terraform init -backend=false, terraform fmt -check -recursive,
   terraform validate, and terraform test (AWS mock provider, plan only).
3. With account verified, terraform plan -out=run.tfplan -var-file=run.tfvars.json.
   Inspect plan for one VM, one encrypted delete-on-termination root disk,
   dynamic public IPv4, restricted SSH, isolated VPC supporting resources,
   schedule and dedicated role; no existing infrastructure modifications.
   Actual plan requires account; mock tests do not. Final approval before apply.
4. Establish independent cleanup trap before apply. Save outputs privately
   (public_ip, ssh_user, instance_id, expires_at are common contract; root_volume_id,
   vpc_id, expiry_schedule for explicit verification). Verify cloud-side
   schedule and guest timer. Common runner uses verified SSH, exact pinned
   Docker/Compose, exact app revision and smoke tests with localhost bindings
   and SSH tunnels. No public DB, backend, frontend or object-storage ports.
5. On success/failure/timeout run terraform destroy -var-file=run.tfvars.json
   with same isolated state. No lease extension/replacement to destroy.
   Verify recorded instance ID is terminated/not found plus recorded root
   EBS volume and VPC IDs absent. If partial failure, inspect only tagged
   run resources and exact names, never delete merely based on region.
6. Run read-only `python3 verify_cleanup.py --run-id <run_id> --account-id <expected-personal-account>`
   checks authorized account, exact run tags, expiry IAM role/schedule group
   names and cross-resource inventory. Any remaining resource/permission
   error is cleanup failure; retry after propagation. Also explicitly verify
   captured instance/volume/VPC IDs independently, as tag lookup alone
   cannot establish absence after tag removal. Retain nonsecret test evidence
   only; discard private saved plans/state in owner's local workflow.

## Offline verification and known limitations

Run `terraform fmt -check -recursive`, `terraform init -backend=false`,
`terraform validate`, and `terraform test`. Mock suite contains only AWS
mock-provider plan tests; no actual resources.

Providerless fallback: `python3 ../run_providerless_checks.py aws` (exact variable
and lease guards from module using built-in Terraform resource only);
`python3 -m unittest discover -s tests -p 'test_verify_cleanup.py'` (AWS
responses mocked). Providerless tests do not prove provider schema or
cloud API behavior. External provider RPC was blocked in previous executor
by "listen unix ... socket: operation not permitted"; no retry to bypass
denial. Full provider validation/mock plan on a suitable environment remains
mandatory before live plan. No provisioning, cloud sign-in or spend occurred.
The separate offline CI workflow runs the pinned real provider schema and mock tests; never interpret providerless results as a live plan.
