#!/usr/bin/env zsh
# usage: run_probe.sh <patch dir from build.py> <work dir>   (no vLLM needed; ~30 min for ~100 tasks at concurrency 4)
set -eu
P=${0:A:h:h:h:h}; cd $P
PD=${1:A}; W=${2:A}; mkdir -p $W
ids=(${(f)"$(ls $PD/*.patch | xargs -n1 basename | sed 's/.patch$//')"})
PROBE_PATCHES=$PD PROBE_CHECK=${CHECK:-$P/scripts/task_validity/repro_probe/probe.py} PROBE_OUT=$W/out PROBE_HIDDEN=0 \
  .venv/bin/python scripts/local_env/run_folders.py --mode probe --submission submissions/v14_e4b --results $W/res \
  --concurrency ${CONC:-4} --task-ids $ids --timeout-seconds 240
