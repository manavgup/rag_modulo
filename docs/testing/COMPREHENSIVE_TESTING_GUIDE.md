# Comprehensive testing guide

## Fast local checks

```bash
make test-atomic
make test-unit-fast
make quick-check
```

## Integration

```bash
make local-dev-infra
make test-integration
```

## End to end

```bash
make test-e2e
```

## Frontend

```bash
cd frontend
npm test -- --watchAll=false
```

## Cloud acceptance

AWS and Azure acceptance lives in `cloud-e2e/` and `.github/workflows/cloud-e2e-acceptance.yml`.
