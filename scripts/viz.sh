#!/usr/bin/env zsh
# Convert run traces and open them in ~/Documents/playground/LLM-visualizer (Replay mode).
#
# usage: scripts/viz.sh [results/<run> ...]     (default: every results/*/ that has traces/)
# env:   PORT (default 8765), VIZ_DIR (default viz/), LLM_VISUALIZER (default ~/Documents/playground/LLM-visualizer)
#
# Traces land in VIZ_DIR/<run>/<task>__PASS|FAIL.jsonl. The visualizer is started with TRACES_DIR=VIZ_DIR,
# so its Replay picker lists these runs (then each run's tasks) instead of its bundled examples.
set -eu
ROOT=${0:A:h:h}
cd "$ROOT"
VIS=${LLM_VISUALIZER:-$HOME/Documents/playground/LLM-visualizer}
VIZ_DIR=${VIZ_DIR:-viz}
.venv/bin/python scripts/trace_to_viz.py "$@" --out "$VIZ_DIR"
echo "open http://127.0.0.1:${PORT:-8765}  ->  Replay  ->  pick a run, then a task"
TRACES_DIR=${VIZ_DIR:A} PORT=${PORT:-8765} exec .venv/bin/python "$VIS/server.py"
