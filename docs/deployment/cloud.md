# Cloud deployment

## Verified path: AWS and Azure E2E

The maintained cloud path is the acceptance pipeline in `cloud-e2e/`.

It provisions a disposable VM with Terraform, deploys Docker Compose over SSH, runs browser acceptance tests, then tears the VM down.

- AWS region: `ca-central-1`
- Azure region: `canadacentral`
- App ports bind to loopback and are reached through an SSH tunnel

![AWS](../assets/diagrams/cloud-aws.png)

![Azure](../assets/diagrams/cloud-azure.png)

Full runbook: [cloud-e2e README](https://github.com/manavgup/rag_modulo/blob/main/cloud-e2e/README.md)

## Other clouds

Generic Compose or Helm deploys are possible, but AWS and Azure are the verified acceptance targets.

IBM Cloud / Code Engine is retired.
