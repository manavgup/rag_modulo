# CI/CD Workflows

## Structure (one workflow per purpose)

- `01-lint.yml` - Ruff, YAML, TOML, and related static checks
- `02-security.yml` - Gitleaks + TruffleHog
- `03-build-secure.yml` - Docker builds (path-filtered)
- `04-pytest.yml` - Unit tests with coverage
- `05-ci.yml` - Atomic tests and static checks
- `06-weekly-security-audit.yml` - Deep vulnerability scan
- `07-frontend-lint.yml` - ESLint
- `08-frontend-tests.yml` - Frontend tests and build
- `dev-environment-ci.yml` - Backend build verification
- `cloud-e2e-acceptance.yml` - AWS and Azure cloud acceptance
- `deploy-docs.yml` - MkDocs to GitHub Pages

## Required PR checks

- Unit Tests
- Backend build verification
- Ruff (Lint + Format)
- Frontend tests and build
- TOML Lint
- YAML Lint
- TruffleHog
- Gitleaks

## Conventions

- Concurrency control: auto-cancels outdated runs
- Smart path filtering: Docker builds only when code/deps change
- All PR workflows run in parallel
