#!/usr/bin/env bash
# Offline regression tests for the lifecycle entry point, using instrumented CLIs.
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT

export PATH="$temp/bin:$PATH"
export HOME="$temp/home"
export LOG="$temp/commands.log"
export ROOT="$temp/project"
export STUB="$temp/bin/poetry"
mkdir -p "$temp/bin" "$HOME" "$ROOT/.devcontainer" "$ROOT/frontend" "$ROOT/.venv"
cp "$script_dir/post-create.sh" "$ROOT/.devcontainer/"
printf 'pyproject fixture\n' > "$ROOT/pyproject.toml"
printf 'python locked fixture\n' > "$ROOT/poetry.lock"
printf 'npm locked fixture\n' > "$ROOT/frontend/package-lock.json"

cat > "$temp/bin/python3" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
echo "python3 $*" >> "$LOG"
[[ "$PWD" == "$ROOT" && "$1" == -c && "$2" == 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else "Python 3.12 required")' ]]
[[ "${FAIL_AT:-}" != python ]] || exit 10
STUB
cat > "$temp/bin/pipx" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
echo "pipx $*" >> "$LOG"
[[ "$PWD" == "$ROOT" && "$PIPX_HOME" == "$HOME/.local/share/pipx" && "$PIPX_BIN_DIR" == "$HOME/.local/bin" ]]
[[ "$*" == "install --force --python $(command -v python3) poetry==2.5.3" ]]
[[ "${FAIL_AT:-}" != pipx ]] || exit 11
mkdir -p "$PIPX_BIN_DIR"
cp "$STUB" "$PIPX_BIN_DIR/poetry"
STUB
cat > "$temp/bin/poetry" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
echo "poetry $*" >> "$LOG"
[[ "$PWD" == "$ROOT" ]]
case "$*" in
  "--version")
    echo "Poetry (version ${STUB_VERSION:-2.5.3})"
    ;;
  "check --lock")
    [[ "${FAIL_AT:-}" != check ]] || exit 12
    ;;
  "env use $(command -v python3)")
    [[ "${FAIL_AT:-}" != env ]] || exit 13
    ;;
  "env info --path")
    echo "${STUB_VENV:-$ROOT/.venv}"
    ;;
  "sync --with dev,test --no-interaction --no-ansi")
    [[ "$POETRY_VIRTUALENVS_CREATE" == true && "$POETRY_VIRTUALENVS_IN_PROJECT" == true && "$POETRY_INSTALLER_RE_RESOLVE" == false ]]
    [[ "${FAIL_AT:-}" != sync ]] || exit 14
    if [[ "${FAIL_AT:-}" == poetry_drift ]]; then
      echo drift >> "$ROOT/poetry.lock"
    fi
    ;;
  *) exit 19 ;;
esac
STUB
cat > "$temp/bin/npm" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
echo "npm $*" >> "$LOG"
[[ "$PWD" == "$ROOT/frontend" && "$CI" == true ]]
[[ "$*" == "ci --no-audit --no-fund" ]]
[[ "${FAIL_AT:-}" != npm ]] || exit 15
if [[ "${FAIL_AT:-}" == drift ]]; then
  echo drift >> "$ROOT/frontend/package-lock.json"
fi
STUB
chmod +x "$temp/bin/"*

run_hook() {
  # Execute from an unrelated working directory; the hook must find its root.
  (cd "$temp"; bash "$ROOT/.devcontainer/post-create.sh")
}
reset_fixture() {
  : > "$LOG"
  printf 'npm locked fixture\n' > "$ROOT/frontend/package-lock.json"
  printf 'python locked fixture\n' > "$ROOT/poetry.lock"
}
assert_failed() {
  local expected="$1" expected_message="${2:-}"
  local status=0 output
  output="$(run_hook 2>&1)" || status=$?
  [[ "$status" == "$expected" ]]
  [[ "$output" != *"postCreate succeeded"* ]]
  if [[ -n "$expected_message" && "$output" != *"$expected_message"* ]]; then
    printf 'Expected failure message: %s\nActual output: %s\n' "$expected_message" "$output" >&2
    return 1
  fi
  if [[ "${FAIL_AT:-}" != npm && "${FAIL_AT:-}" != drift && "${FAIL_AT:-}" != poetry_drift ]]; then
    if grep -q '^npm ' "$LOG"; then
      echo "npm ran after failure at ${FAIL_AT:-guard}" >&2
      return 1
    fi
  fi
}

reset_fixture
output="$(run_hook)"
[[ "$output" == *"postCreate succeeded: Poetry 2.5.3 and npm dependencies installed from lockfiles"* ]]
cat > "$temp/expected.log" <<EOF
python3 -c import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else "Python 3.12 required")
pipx install --force --python $(command -v python3) poetry==2.5.3
poetry --version
poetry check --lock
poetry env use $(command -v python3)
poetry env info --path
poetry sync --with dev,test --no-interaction --no-ansi
npm ci --no-audit --no-fund
EOF
diff -u "$temp/expected.log" "$LOG"
[[ "$(cat "$ROOT/frontend/package-lock.json")" == 'npm locked fixture' ]]

for step in python pipx check env sync npm; do
  reset_fixture
  export FAIL_AT="$step"
  case "$step" in
    python) assert_failed 10 ;;
    pipx) assert_failed 11 ;;
    check) assert_failed 12 ;;
    env) assert_failed 13 ;;
    sync) assert_failed 14 ;;
    npm) assert_failed 15 ;;
  esac
done

reset_fixture
export FAIL_AT=drift
assert_failed 1 "postCreate failed: dependency lockfile changed"
reset_fixture
export FAIL_AT=poetry_drift
assert_failed 1 "postCreate failed: dependency lockfile changed"
unset FAIL_AT

reset_fixture
export STUB_VERSION=2.5.2
assert_failed 1 "postCreate failed: expected Poetry 2.5.3, got Poetry (version 2.5.2)"
unset STUB_VERSION

reset_fixture
mkdir -p "$temp/other-venv"
export STUB_VENV="$temp/other-venv"
assert_failed 1 "postCreate failed: expected virtualenv $ROOT/.venv, got $STUB_VENV"
unset STUB_VENV

echo "postCreate regression checks passed (success + 10 failure paths)"
