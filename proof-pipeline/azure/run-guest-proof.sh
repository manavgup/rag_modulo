#!/usr/bin/env bash
# Proposed private-repo payload entrypoint. No provider API calls, no SSH/static credentials.
set -euo pipefail
umask 077
phase=$1; work=$2; config=$3
[[ "$work" == /home/ragrunner/rag-proof-code647 && "$config" == /etc/ragproof/config.json && $(id -un) == ragrunner ]]
export BUNDLE_DIR="$work/source" PRIVATE_DESTINATION="$work/exact" PRIVATE_TOOL_DIR="$work/tools" PRIVATE_RUNTIME_DIR="$work/runtime" RAG_CLOUD_PROVIDER=azure
export HARNESS_DIR="$PRIVATE_DESTINATION/harness"
# Reserve ten minutes for evidence before work deadline, itself 30 min before lease expiry.
export RAG_CLOUD_TEST_DEADLINE_EPOCH_MS=$(python3 - "$config" <<'PY'
import json,sys,datetime as d
c=json.load(open(sys.argv[1]));print(int((d.datetime.fromisoformat(c['work_deadline'])-d.timedelta(minutes=10)).timestamp()*1000))
PY
)
if [[ "$phase" == bootstrap ]]; then
  python3 "$BUNDLE_DIR/restore_from_generated_bundle.py" --bundle "$BUNDLE_DIR" --out "$PRIVATE_DESTINATION"
  bash "$BUNDLE_DIR/orchestration/bootstrap_disposable_vm.sh"
  exit 0
fi
[[ "$phase" == acceptance ]]
# A new runuser process launched by systemd sees the now-active Docker group.
set +e
bash "$BUNDLE_DIR/orchestration/run_vm_acceptance.sh"
rc=$?
set -e
python3 "$BUNDLE_DIR/collect_evidence.py" --config "$config" --work "$work" --exit-code "$rc"
exit "$rc"
