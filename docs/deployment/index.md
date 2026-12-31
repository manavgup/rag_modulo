# Deployment

## Local

```bash
make local-dev-infra
make local-dev-all
```

![Local infrastructure](../assets/diagrams/local-infra.png)

## Production Compose

```bash
make prod-start
```

## Kubernetes

```bash
helm install rag-modulo deployment/helm/rag-modulo
```

## Cloud acceptance

Verified ephemeral deploys run on AWS and Azure:

- Workflow: `.github/workflows/cloud-e2e-acceptance.yml`
- Runbook: `cloud-e2e/README.md`

![AWS](../assets/diagrams/cloud-aws.png)

![Azure](../assets/diagrams/cloud-azure.png)

IBM Cloud / Code Engine deployment is retired.
