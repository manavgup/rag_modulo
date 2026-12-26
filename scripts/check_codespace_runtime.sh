#!/usr/bin/env bash
# Optional smoke: only connect to an explicitly selected, running test Codespace.
set -euo pipefail

fail() {
  printf '::error::Codespace smoke unavailable or failed: %s\n' "$1" >&2
  exit 1
}

[[ -n "${GH_TOKEN:-}" ]] || fail "CODESPACES_TEST_TOKEN is not configured; no runtime was tested"
[[ "${CODESPACE_NAME:-}" =~ ^[a-zA-Z0-9][a-zA-Z0-9-]*$ ]] || fail "invalid Codespace name"
[[ "${GITHUB_SHA:-}" =~ ^[a-f0-9]{40}$ ]] || fail "invalid workflow commit SHA"
command -v jq >/dev/null 2>&1 || fail "jq is required on the workflow runner; no runtime was tested"

# Do not provision, start, stop or delete a Codespace. Confirm the selected one
# already exists in the repository and is running. The API can fail independently
# of the application, which must be reported as unavailable, not passed.
if ! spaces=$(gh codespace list --repo "$GITHUB_REPOSITORY" --json name,state --limit 100); then
  fail "Codespaces API inaccessible; no runtime was tested"
fi
if ! jq -e --arg name "$CODESPACE_NAME" \
    '[.[] | select(.name == $name and .state == "Available")] | length == 1' \
    >/dev/null <<<"$spaces"; then
  fail "selected Codespace is not running or accessible; no runtime was tested"
fi

# Execute the real remote probes via non-interactive SSH. Pipefail preserves a
# genuine remote error even when tee succeeds. The sentinel is emitted only
# after completion of every probe so a no-op SSH process cannot pass.
if ! gh codespace ssh --codespace "$CODESPACE_NAME" -- -T "bash -s -- $GITHUB_SHA" \
    < scripts/codespace-runtime-probes.sh 2>&1 | tee codespace-smoke.log; then
  fail "remote probes failed (see log)"
fi
grep -Fx "CODESPACE_RUNTIME_SMOKE_OK=$GITHUB_SHA" codespace-smoke.log >/dev/null \
  || fail "missing remote success evidence"
