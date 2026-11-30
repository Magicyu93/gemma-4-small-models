#!/usr/bin/env zsh
# Whole-suite regression check: every patch of a set applied to the base code in the task's own container, then
# the repo's whole existing test suite (scripts/eval/fullsuite/check.py). No model needed; it uses the docker
# sandbox, so don't run it next to a timed agent eval.
#
# usage: scripts/eval/fullsuite/run.sh <set> [<set> ...]        (CONC=8 by default)
#   <set> = base1 | base2 (no patch; two runs, to spot flaky tests) | gold | <run name under results/>
# Writes results/fullsuite/<set>/{patches,out,res}; scripts/eval/fullsuite/wide.py turns them into the wide_*
# columns of metrics.py. Rerunning a set skips env folders that are already done.
set -eu
ROOT=${0:A:h:h:h:h}
cd "$ROOT"
for name in "$@"; do
  D=results/fullsuite/$name
  python3 scripts/eval/fullsuite/wide.py build "$name" "$D"
  ids=(${(f)"$(cat $D/ids.txt)"})
  (( ${#ids} )) || { echo "$name: no patches"; continue; }
  PROBE_PATCHES=$ROOT/$D/patches PROBE_CHECK=$ROOT/scripts/eval/fullsuite/check.py PROBE_OUT=$ROOT/$D/out PROBE_HIDDEN=0 \
    .venv/bin/python scripts/local_env/run_folders.py --mode probe --submission submissions/v16_a4_e4b \
    --results $D/res --concurrency ${CONC:-8} --task-ids $ids --timeout-seconds 240 > $D/run.log 2>&1 \
    || echo "$name: run_folders exit $? (see $D/run.log)"
  echo "$name: $(ls $D/out | wc -l) of ${#ids} outputs"
done
python3 scripts/eval/fullsuite/wide.py parse
[[ -n "${NO_SUMMARY:-}" ]] || PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval/run_summary.py
