# Testing

## Commands

```bash
make test-atomic
make test-unit-fast
make test-integration
make test-e2e
make test-all
```

Integration and E2E need `make local-dev-infra`.

## Layout

- `tests/unit/`
- `tests/integration/`
- `tests/api/`
- `frontend` Jest tests
- `cloud-e2e/` for AWS and Azure acceptance

See [running tests](running.md) and [strategy](strategy.md).
