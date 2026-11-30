#!/usr/bin/env zsh
# Refresh the per-test baseline that scripts/eval/metrics.py uses for partial credit: every task's test patch run
# on the base code (MODE=empty) and with the gold patch (MODE=gold) in the current fixed env. No model needed, but it
# uses the docker sandbox, so don't run it next to a timed agent eval (CPU contention adds time-limit failures).
#
# usage: scripts/eval/baseline.sh            (CONC=4 by default)
# Writes results/baseline/fixed_{empty,gold}.new, then swaps them in only if both have 129 grader logs.
# metrics.py prefers results/baseline/ over the 2026-11-16 results/task_validity/runs/ baseline; cached
# eval_metrics.json files are recomputed automatically (the baseline is part of their cache key).
set -eu
ROOT=${0:A:h:h:h}
cd "$ROOT"
SUB=${SUB:-submissions/v16_a4_e4b}   # not run; eval_fixed.sh only needs a submission dir
for mode in empty gold; do
  out=results/baseline/fixed_${mode}.new
  rm -rf $out
  MODE=$mode NO_VIZ=1 NO_STATS=1 scripts/eval_fixed.sh e4b $SUB $out --concurrency ${CONC:-4} --display quiet
done
ok=1
for mode in empty gold; do
  n=$(find results/baseline/fixed_${mode}.new -path "*test_outputs/*.log" -printf "%f\n" | sort -u | wc -l)
  echo "fixed_${mode}: $n grader logs"
  (( n == 129 )) || ok=0
done
if (( ok )); then
  for mode in empty gold; do
    rm -rf results/baseline/fixed_${mode}
    mv results/baseline/fixed_${mode}.new results/baseline/fixed_${mode}
  done
  echo "baseline swapped in; regenerating results/run_summary.html"
  .venv/bin/python scripts/eval/run_summary.py
else
  echo "baseline incomplete: kept the old one (.new dirs left for inspection)" >&2
  exit 1
fi
