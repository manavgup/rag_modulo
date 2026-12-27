# Ephemeral Azure Compose smoke runner

This standalone Terraform root is the provider-specific half of a portable
AWS/Azure test. It creates no AKS cluster, database, registry, or persistent
hosting and does not modify the existing IBM Cloud root. Both providers must
use the same reviewed Compose setup, pinned x86-64 application image digests,
smoke/teardown contract. See the [shared runbook](../README.md) for the
existing repository startup and readiness commands. Successful VM boot or
SSH alone is **not** application validation.

## Proposed bounds

- One Canada Central Linux pay-as-you-go Standard_D8as_v5 (8 vCPUs, 32 GiB)
  by default, or optional Standard_D16as_v5 (16 vCPUs, 64 GiB).
- Disposable 150-GiB (100–200 allowed) standard SSD LRS OS disk, Azure-managed
  encryption at rest; no retained data, snapshots, or extra disks.
- Dedicated uniquely named resource group, VNet/subnet, NIC and Standard
  public IP. SSH limited to the operator's precise IPv4 /32. Explicit deny of
  every other inbound port, including all application/database ports. Use SSH
  local port forwarding for inspection.
- Canonical Ubuntu 24.04 x64 Gen2, explicit available Marketplace version,
  never latest, secure boot/vTPM and SSH public key only; no VM identity.
- Expiry must be 30 minutes to 3 hours from fresh plan. Native UTC daily
  auto-shutdown is a **compute-only backstop** at the expiry minute; it is not
  a guarantee of deletion. Managed disk/static public IP continue to cost
  money. Independent external cleanup must destroy and verify absence of
  the entire dedicated group even after a partial apply, lost runner, or
  failed test.

No Azure resources have been provisioned. These are resource/time constraints,
not enforced dollar limits; automatic subscription registration is disabled.

## Offline checks (no login)

From this module root in a normal Terraform-capable environment:

```bash
terraform fmt -check -recursive
terraform init -backend=false -input=false
terraform validate
expiry="$(python3 -c 'from datetime import datetime, timedelta, timezone; print((datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"))')"
terraform test -var="expires_at=$expiry"
```

The provider pin is azurerm 4.65.0 with signed checksums in the lockfile. Test
runs use mock_provider and plan commands; no Azure API operations or credentials.
The generated fixture is a disposable test public key whose private part was
discarded, and the fixture image version/IP are not real deployment selections.
The mock provider still needs the real local schema, so normal provider IPC is
required; init only needs public registry access.

## Before an independently approved paid run

Use an explicitly approved personal test subscription, not corporate/production.
Confirm account/subscription identity, policy, VM quota, image availability and
current costs. The authorized controller needs read/plan/create/delete rights
for only the disposable group and relevant compute/network/shutdown facilities
(resource-group creation requires appropriate subscription-scope permission).
Do not add Owner, role-assignment, secret-management, or persistent hosting
permissions. Ask the subscription owner to pre-register Microsoft.Compute,
Microsoft.Network, Microsoft.DevTestLab and Microsoft.Resources if necessary.
An independent authorized cleanup identity/controller must be in place first.

Read-only checks after account approval:

```bash
az vm list-skus --location canadacentral --resource-type virtualMachines \
  --size Standard_D8as_v5 --all --output table
az vm image list --location canadacentral --publisher Canonical \
  --offer ubuntu-24_04-lts --sku server --all \
  --query '[].{version:version,architecture:architecture}' --output table
```

Pick an actual supported trusted-launch/Gen2 image version; don't guess or
bypass quota restrictions. No resource creation is authorized by this prototype.

## Shared runner interface and mandatory cleanup

Inputs: subscription_id (the explicit approved personal sandbox), run_id,
location, vm_size, disk_size_gb, ubuntu_image_version, admin_ssh_public_key,
ssh_source_cidr and expires_at.
Shared outputs: public_ip, ssh_user, expires_at and instance_id; resource_group
is Azure-specific. Only the cloud-specific location/image/VM selection differs
from the AWS module. Bootstrap is via verified SSH, as on AWS; arbitrary custom data is not accepted.
Never put private SSH keys, API keys, PATs, credentials, or actual documents
in the bootstrap, config, plan/state or logs. Use approved CLI/OIDC in the
separate authorized controller. Keep local run state in a unique restricted
scratch directory (0700, umask 077) outside version control; retain it until
teardown verification.

Before applying, use a fresh run ID and confirm its group does not already
exist. Review a fresh real plan; reject extras outside the expected module.
Recheck wall-clock expiry immediately before an approved apply, not merely when
the plan was saved. Establish independent expiry-triggered cleanup before
starting the VM. Record exact VM/image/Docker/application digest choices.
Verify the host key from the authenticated Azure management plane before
trusting SSH. Run the bounded common smoke suite and preserve failures.

On success, failure, timeout, or partial apply, destroy with the run's isolated
state and verify group absence in the same approved subscription using
`python3 verify_cleanup.py --run-id <verified-run-id> --subscription-id <approved-id>`.
The checker verifies the active subscription then checks exact group absence
in that subscription. Only successful CLI exit with result false is proof;
command failure or true is not success.
If Terraform destroy fails, verify exact group ID and run tags before the
authorized group-deletion fallback; never remove unrelated or reused groups.
Wait until the group and disk, public IP, VNet and shutdown schedule are gone.
Escalate cleanup failure; never report a failed smoke or incomplete cleanup as
green. Delete local scratch state and disposable credentials only afterwards.

## Illustrative retail USD cost (rechecked 2026-12-27)

| Meter | Rate |
| --- | --- |
| D8as v5 Linux pay-as-you-go (default) | $0.384/hour |
| D16as v5 Linux pay-as-you-go (optional fast) | $0.768/hour |
| Standard SSD E15 LRS, 256-GiB tier for 150-GiB disk | $21.12/month (~$0.0289/hour, prorated) |
| Standard static IPv4 | $0.005/hour |
| Standard SSD I/O | $0.002 per 10,000 transactions |

Approximately $0.418/hour base for the default, or $0.802/hour for the
optional fast size ($2.41 for 3h), before I/O,
network egress, taxes and subscription-specific charges. No reservation or
commitment. Recheck rates before approval; stopping compute does not stop
disk/network charges.

Official sources: [Azure public retail pricing API](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices),
[Dasv5 sizing](https://learn.microsoft.com/azure/virtual-machines/sizes/general-purpose/dasv5-series),
[disk billing](https://learn.microsoft.com/azure/virtual-machines/disks-types),
[auto-shutdown](https://learn.microsoft.com/azure/virtual-machines/auto-shutdown-vm),
[VM billing states](https://learn.microsoft.com/azure/virtual-machines/states-billing).

## Prototype provenance

Rebuilt from the locally authored original on repository base
1408181f651d9ac1a3c0c99e9f23e0e823bf7701 after the executor restarted.
This is not a byte-exact recovery of the old patch (new throwaway public key
and formatting/runbook reconstruction). Prior original patch SHA-256 was
c40a895608ddae3ede503467f90399254f7923a06ee07994fea3359e5aa3e38d.
The original signed provider init succeeded, but local Azure provider schema
and full mocked plan were blocked by the sandbox's local Unix socket policy.
No attempt to circumvent that policy has been made. Providerless Terraform
validation and input/TTL regression tests reuse the exact variables and VM
precondition; these tests do not substitute for true provider mock plans.

Previous providerless verification passed 11 input/TTL cases. The current
root adds explicit subscription selection and a stale-plan guard. Run
`python3 ../run_providerless_checks.py azure` as a narrow fallback when plugin
IPC is unavailable; the actual provider schema and mock tests remain required.
No actual infrastructure/app smoke has been performed.
