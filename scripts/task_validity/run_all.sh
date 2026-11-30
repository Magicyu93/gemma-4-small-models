#!/usr/bin/env zsh
# A: stock official env (all 129); B: official harness + per-image corrected wheels. Each: gold x2, empty x1.
# Concurrency: stock 3 containers + 2 env dirs x 2 containers = about 7 at once.
S=${0:A:h}; P=${S:h:h}
cd $P
if [[ ${1:-} == one ]]; then  # one <tasks.jsonl> <results> <image> <mode> <conc>
  shift; mkdir -p $2.tmp; export TMPDIR=$2.tmp   # private wheel-tar cache (harness caches /tmp/swegemma_sp_cache_v8 by name only)
  args=(eval --tasks $1 --snapshots-dir competition_data/snapshots --results-dir $2 --image $3
        --submission-dir submissions/igor_v2_e4b --sandbox docker --display quiet --concurrency $5)
  if [[ $4 == empty ]]; then .venv/bin/swegemma $args --skip-agent-patch > $2.log 2>&1
  else .venv/bin/python $S/gold_check.py $args > $2.log 2>&1; fi
  rc=$?; rm -rf $2.tmp; exit $rc   # wheel-tar cache is never read after the run
fi
if [[ ${1:-} == envdir ]]; then  # envdir <tag>
  t=$2; img=swebench-sandbox:official
  [[ $t == requests-* ]] && img=swebench-sandbox:official-httpbin
  for m in gold1 gold2 empty; do $0 one $S/envs/$t/tasks.jsonl $S/runs/fixed_$m/$t $img ${m%[12]} 2; done
  exit 0
fi
mkdir -p $S/runs/fixed_gold1 $S/runs/fixed_gold2 $S/runs/fixed_empty
( for m in gold1 gold2 empty; do $0 one competition_data/tasks.jsonl $S/runs/stock_$m swebench-sandbox:official ${m%[12]} 3; done ) &
ls $S/envs | xargs -P 2 -I{} $0 envdir {}
wait
echo ALL_DONE
