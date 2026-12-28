# Azure disposable RAG acceptance pipeline

One protected GitHub Actions workflow builds the payload from exact approved
Git commits, validates the actual guard and identity configuration, creates a
saved Terraform plan, applies only matching owner-approved plan/scope digests,
runs the genuine UI and storage acceptance inside a private temporary VM, and
cleans up the target resources. No manual app-package uploads, static client
secrets, SSH, public app endpoints, public storage or public evidence artifacts.

See [owner setup and retirement](OWNER-BOOTSTRAP.md) for the one-time
administrator-authenticated control setup before the unprivileged workflow can
authenticate. The unconfigured example deliberately fails before cloud access.
Exact reviewed source refs and source-review metadata must satisfy the common
guide; public source commits must be reachable from reviewed main unless the
independently approved protected draft-proof mode in the common guide is satisfied. GitHub
environment owner approval, exact branch restriction and no administrator
bypass are mandatory.

The accepted configuration is one Canada Central Standard_D16as_v5
(16 vCPU/64 GiB) VM with 150 GiB disk, a bounded three-hour lease and a current
price estimate no greater than US$5, not a billing cap. The identity and private
Blob transport are separately scoped. Every inbound connection is denied.
A fresh ephemeral provider session, immutable payload digest and independent
scheduled cleanup are required before provisioning.

The VM uses its scoped temporary managed identity to retrieve the exact
CI-generated payload and publish bounded private evidence. The workflow verifies
the actual UI, genuine authenticated session, four complete annual reports,
six queries, independent stored-vector counts and citations; it then validates
a destroy plan and verifies empty target inventory. The independent Azure
Automation schedule removes the exact target even if Actions are interrupted.
After private evidence retrieval, retire the dedicated guard, role assignments
and definitions using the reviewed owner command; verify resource/role absence
and billing after billing data settles.

Offline fixture tests and provider schema validation are not live evidence.
A successful application proof requires real cloud resource checks, actual
browser and storage acceptance, and verified target and control retirement.
