#!/usr/bin/env zsh
# usage: compare_study.sh <tag> [port]   (write scripts with the model, run them under both patches in containers, judge)
cd ${0:A:h:h:h}
tag=$1; port=${2:-8001}; pairs=${3:-results/replay/pairs.json}; O=results/replay/compare/$tag
python3 -B scripts/v24/compare_study.py write --tag $tag --port $port --pairs $pairs
for b in $O/batch<->(N); do
  ids=($(ls $b/patches | sed 's/\.patch$//'))
  PROBE_PATCHES=$b/patches PROBE_CHECK=scripts/v24/compare_check.py PROBE_OUT=$b/out PROBE_HIDDEN=0 PYTHONDONTWRITEBYTECODE=1 \
    .venv/bin/python -B scripts/local_env/run_folders.py --mode probe --submission submissions/v24e_e4b --results $b/res \
    --concurrency 6 --task-ids $ids --timeout-seconds 240 > $b/run.log 2>&1
  echo "${b:t}: ran $(ls $b/out 2>/dev/null | wc -l) of ${#ids}"
done
python3 -B scripts/v24/compare_study.py judge --tag $tag --port $port --pairs $pairs
