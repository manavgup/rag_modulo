#!/usr/bin/env bash
# Install the checked-in project lockfiles using a pinned Poetry CLI.
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
repo_root="$(pwd -P)"
poetry_version=2.5.3

# Store the original lockfile hashes so a successful hook can never hide drift.
lock_hashes="$(sha256sum poetry.lock frontend/package-lock.json)"
python="$(command -v python3)"
"$python" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else "Python 3.12 required")'

# The Python devcontainer feature supplies pipx. Keep Poetry isolated from the
# project virtualenv and use a fixed version, not a downloaded installer script.
export PIPX_HOME="$HOME/.local/share/pipx"
export PIPX_BIN_DIR="$HOME/.local/bin"
export PATH="$PIPX_BIN_DIR:$PATH"
pipx install --force --python "$python" "poetry==$poetry_version"
poetry="$PIPX_BIN_DIR/poetry"
actual_poetry_version="$("$poetry" --version)"
[[ "$actual_poetry_version" == "Poetry (version $poetry_version)" ]] || {
  echo "postCreate failed: expected Poetry $poetry_version, got $actual_poetry_version" >&2
  exit 1
}

# Fail rather than re-resolving stale dependencies or using a global venv.
export POETRY_VIRTUALENVS_CREATE=true
export POETRY_VIRTUALENVS_IN_PROJECT=true
export POETRY_INSTALLER_RE_RESOLVE=false
"$poetry" check --lock
"$poetry" env use "$python"
actual_venv="$("$poetry" env info --path)"
[[ "$(realpath -e -- "$actual_venv")" == "$repo_root/.venv" ]] || {
  echo "postCreate failed: expected virtualenv $repo_root/.venv, got $actual_venv" >&2
  exit 1
}
"$poetry" sync --with dev,test --no-interaction --no-ansi

# npm ci installs exactly the checked-in frontend lockfile.
(cd frontend && CI=true npm ci --no-audit --no-fund)

# Both package managers must succeed without changing a lockfile.
[[ "$(sha256sum poetry.lock frontend/package-lock.json)" == "$lock_hashes" ]] || {
  echo "postCreate failed: dependency lockfile changed" >&2
  exit 1
}
echo "postCreate succeeded: Poetry $poetry_version and npm dependencies installed from lockfiles"
