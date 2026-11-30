#!/usr/bin/env zsh
# usage: run.sh <dir from build.py> [task ids...]   (no vLLM needed; CONC=8 default)
set -eu
P=${0:A:h:h:h:h}; cd $P
D=${1:A}; shift
if (( $# )); then ids=($@); else ids=(${(f)"$(cat $D/ids.txt)"}); fi
PROBE_PATCHES=$D/patches PROBE_CHECK=$D/check.py PROBE_OUT=$D/out PROBE_HIDDEN=0 \
  .venv/bin/python scripts/local_env/run_folders.py --mode probe --submission submissions/v16_a4_e4b --results $D/res \
  --concurrency ${CONC:-8} --task-ids $ids --timeout-seconds 240
