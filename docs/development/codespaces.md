# GitHub Codespaces Development

This guide explains how to use GitHub Codespaces for development with RAG Modulo.

## What is GitHub Codespaces?

GitHub Codespaces provides cloud-based development environments that run in your browser. It uses the same Dev Container configuration as your local development, ensuring consistency across all environments.

## Quick Start

### 1. Create a Codespace

1. **Go to your GitHub repository**
2. **Click "Code" button**
3. **Click "Codespaces" tab**
4. **Click "Create codespace on main"** (or your current branch)

### 2. Wait for Setup (2-3 minutes)

The Codespace will:
- ✅ Build the Dev Container
- ✅ Install all dependencies
- ✅ Configure VS Code extensions
- ✅ Set up the development environment

### 3. Start Development

```bash
# In Codespace terminal
root ➜ /workspace $ make local-dev-all
root ➜ /workspace $ make local-dev-status
```

## Codespaces Benefits

### ✅ Consistent Environment
- **Same Dev Container** as local development
- **Same VS Code extensions** and settings
- **Same development tools** (make, git, curl, etc.)
- **Same Python environment** and dependencies

### ✅ Zero Local Setup
- **No Docker Desktop** required
- **No VS Code installation** required
- **No Python installation** required
- **Just a web browser!**

### ✅ Cross-Platform
- **Works on any device** (Windows, Mac, Linux, Chromebook, iPad)
- **Same experience** everywhere
- **No platform-specific issues**

### ✅ Team Collaboration
- **Share Codespaces** with team members
- **Consistent onboarding** for new developers
- **Easy debugging** and pair programming

## Development Workflow

### Typical Codespace Session

```bash
# 1. Create Codespace (once)
# 2. Start development environment
root ➜ /workspace $ make local-dev-all

# 3. Edit code in VS Code (browser)
# 4. Test changes immediately
# 5. Commit and push changes
```

### Hot Reloading in Codespaces

- ✅ **Backend changes**: Edit Python files → Save → Test immediately
- ✅ **Frontend changes**: Edit React files → Save → Browser updates
- ✅ **No restarts needed** for most changes

## Port Forwarding

Only the two application ports are intentionally forwarded by default:

- **Frontend**: port 3000
- **Backend API**: port 8000

In the Codespaces web editor, open the **Ports** panel and verify that both
ports have **Private** visibility before opening the generated forwarded
address. A private link requires GitHub authentication; use that link rather
than a localhost URL in your browser. Ports 5001 (MLflow), 5432 (PostgreSQL),
19530 (Milvus), storage, Redis, MCP, test ports, and other unlisted listeners
are not automatically forwarded. Use infrastructure locally from within the
Codespace terminal when necessary.

GitHub Codespaces defaults forwarded ports to Private. The devcontainer port
attributes restrict automatic forwarding, not the visibility setting itself.
Never change visibility to Public or Organization for this development
environment: its existing development/test configuration can bypass application
authentication and may use default credentials. Only use synthetic data and
development credentials here. Do not forward infrastructure ports in a browser.

For an existing Codespace, rebuild the container to pick up the new allowlist,
and check the Ports panel for previously forwarded ports. Remove any unnecessary
forwarding and set the remaining application ports to Private. With the GitHub
CLI, `gh codespace ports --codespace <name>` lists forwarded ports;
`gh codespace ports visibility 3000:private 8000:private --codespace <name>`
sets the application visibility. Keep these links private. On eligible
organization-owned Codespaces, administrators can also restrict port visibility
to Private using the organization's Codespaces policy.

[GitHub port-forwarding documentation](https://docs.github.com/en/codespaces/developing-in-a-codespace/forwarding-ports-in-your-codespace)
and [organization visibility policy](https://docs.github.com/en/codespaces/managing-codespaces-for-your-organization/restricting-the-visibility-of-forwarded-ports).

## VS Code Features

### ✅ Full VS Code Experience
- **IntelliSense** and code completion
- **Debugging** with breakpoints
- **Git integration** with GitHub
- **Terminal** with full shell access
- **File explorer** and search

### ✅ Pre-configured Extensions
- **Python** (Pylance, debugging)
- **Ruff** (linting and formatting)
- **Docker** (container management)
- **GitHub Copilot** (AI code completion)
- **Jupyter** (notebook support)

## Environment Variables

The Codespace automatically sets:
- `DEVELOPMENT_MODE=true`
- `TESTING=true`
- `SKIP_AUTH=true`
- `PYTHONPATH=/app:/app/rag_solution:/app/vectordbs`

## Docker Commands

All Docker commands work in Codespaces:

```bash
# Build development images
root ➜ /workspace $ make local-dev-infra

# Start services
root ➜ /workspace $ make local-dev-all

# Check status
root ➜ /workspace $ make local-dev-status

# View logs
root ➜ /workspace $ make logs

# Validate environment
root ➜ /workspace $ make local-dev-status
```

## Troubleshooting

### Common Issues

#### 1. Codespace Creation Fails
- **Check repository permissions** (public or you have access)
- **Verify Dev Container configuration** (`.devcontainer/devcontainer.json`)
- **Try creating on a different branch**

#### 2. Services Not Starting
```bash
# Check if Docker is running
root ➜ /workspace $ docker ps

# Restart development environment
root ➜ /workspace $ make local-dev-stop && make local-dev-all
```

#### 3. Port Forwarding Issues
- **Check port forwarding** in Codespace settings
- **Verify services are running** on correct ports
- **Try accessing via Codespace URL** instead of localhost

### Performance Tips

- **Use smaller Codespace** for simple tasks
- **Stop unused services** to save resources
- **Clean up Docker images** periodically
- **Use Codespace prebuilds** for faster startup

## Cost Considerations

- **Codespaces are billed** by usage (CPU, memory, storage)
- **Stop Codespaces** when not in use
- **Use appropriate machine size** for your needs
- **Consider prebuilds** for frequently used environments

## Integration with Local Development

### Seamless Workflow
- **Local development**: Use VS Code + Dev Container
- **Cloud development**: Use Codespaces
- **Same configuration**: Both use `.devcontainer/devcontainer.json`
- **Same commands**: All `make` targets work in both

### When to Use Each

#### Use Local Development When:
- **Fast iteration** needed
- **Offline development** required
- **Cost is a concern**
- **Full control** over environment

#### Use Codespaces When:
- **Team collaboration** needed
- **Consistent environment** required
- **Cross-platform** development
- **Easy onboarding** for new developers

## Advanced Features

### Codespace Prebuilds
- **Faster startup** times
- **Pre-installed dependencies**
- **Custom machine images**
- **Team-wide consistency**

### Codespace Secrets
- **Environment variables** from GitHub Secrets
- **API keys** and credentials
- **Database connections**
- **Secure configuration**

### Codespace Lifecycle
- **Automatic shutdown** after inactivity
- **Persistent storage** for data
- **Snapshot and restore** capabilities
- **Export and import** configurations

## Best Practices

### Creation Methods

#### Manual Creation (Recommended for Development)
- **Daily development work** - Create Codespaces manually for coding
- **Debugging sessions** - Use for troubleshooting issues
- **Code reviews** - Create for PR review and testing
- **Team collaboration** - Share Codespaces for pair programming

#### Optional manual runtime smoke
- PR verification does not create a Codespace automatically.
- A maintainer may opt in to the manual runtime smoke on a previously prepared, already-running dedicated test Codespace.

### Development
- **Commit frequently** to save work
- **Use branches** for feature development
- **Test in Codespace** before merging
- **Clean up resources** when done

### Team Collaboration
- **Share Codespaces** for debugging
- **Use consistent naming** for Codespaces
- **Document environment** requirements
- **Train team members** on Codespace usage

### Security
- **Use GitHub Secrets** for sensitive data
- **Limit Codespace access** to team members
- **Regular security updates** in Dev Container
- **Monitor Codespace usage** and costs

## Optional Codespace Runtime Smoke

`.github/workflows/codespace-testing.yml` runs only by manual dispatch. Ordinary PR CI is separate and does not create or run tests in a Codespace. The PR dev-container info workflow posts setup instructions; Development Environment CI and Makefile Testing validate their applicable changes without claiming live Codespace runtime.

The optional smoke connects to an exact, maintainer-selected, already-running dedicated test Codespace. The checkout must be clean and match the chosen workflow SHA. The maintainer must prepare and start the application services separately. No Codespace is automatically created, started, stopped or deleted.

The Actions runner and remote Codespace need Bash and `jq`; GitHub CLI is required on the runner, and Git, curl and Poetry in the Codespace. Before configuring any token, a maintainer must create and protect the GitHub Actions environment `codespace-smoke` with required reviewers and trusted deployment branch restrictions. GitHub may create an unprotected environment on its first use, so do not add credentials before the protections are in place. If an authorized dedicated test-account token is later needed, store it only as the environment-scoped `CODESPACES_TEST_TOKEN` secret, with the minimum required access. Never put a personal token in repository-level secrets.

Manual smoke checks API local-component health, frontend HTTP application HTML and CLI help. It does not run full unit, integration or browser tests, validate hot reloading or prove external provider functionality. Missing prerequisites, API or SSH failures, and failing probes produce a failed run, not successful runtime evidence. Starting or keeping the test Codespace running is a maintainer action and may incur usage charges.

---

*GitHub Codespaces provides a powerful cloud-based development environment that maintains consistency with your local Dev Container setup while enabling seamless team collaboration.*
