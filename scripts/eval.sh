#!/usr/bin/env zsh
# Run the official, unmodified swegemma harness (.venv, official wheelhouse) against a local vLLM
# server started by scripts/serve.py.
#
# usage: scripts/eval.sh <e4b|e2b> <submission-dir> <results-dir> [extra swegemma eval args...]
#   e.g. scripts/eval.sh e4b submissions/igor_v2_e4b results/igor_v2_e4b --task-ids $(cat task_lists/valid47.txt) --concurrency 4
#
# Nothing here patches the harness. Two things are passed as documented CLI flags:
#   * the submission's eval_config.yaml limits: the public CLI never reads that file (the scorer
#     applies it), so without these flags you get the CLI defaults (60 min, no tool-call cap).
#     Set NO_EVAL_CONFIG=1 to run with the bare CLI defaults instead.
#   * --image swebench-sandbox:official, built unchanged from competition_data/docker/Dockerfile.sandbox
# Data layout is the competition zip as-is: swegemma finds sandbox/setup.py, wheels/, graphs/ and
# embeddings/ next to competition_data/tasks.jsonl on its own.
#
# When the eval ends, the run's traces are converted into viz/<run>/ (scripts/trace_to_viz.py), so the
# visualizer lists it after a page reload. Set NO_VIZ=1 to skip, VIZ_DIR to change the folder. Then
# scripts/phase_stats.py writes results/<run>/phase_stats.csv and .md (NO_STATS=1 skips).
set -eu
ROOT=${0:A:h:h}
cd "$ROOT"
SIZE=${1:?e4b|e2b}; SUB=${2:?submission dir}; RES=${3:?results dir}; shift 3
case $SIZE in e4b) PORT=8001 ;; e2b) PORT=8002 ;; *) echo "unknown size $SIZE" >&2; exit 2 ;; esac
PORT=${PORT_OVERRIDE:-$PORT}
URL="http://127.0.0.1:$PORT/v1"
curl -sf "$URL/models" >/dev/null || { echo "no vLLM server on $URL; start: .venv/bin/python scripts/serve.py $SIZE" >&2; exit 1; }

alias="gemma-4-$SIZE-it-qat-w4a16-ct"
grep -rq --include="*.yaml" "model: *$alias" "$SUB" || { echo "$SUB declares no model: $alias in its yaml files" >&2; exit 1; }

budget_args=()
if [[ -z "${NO_EVAL_CONFIG:-}" ]]; then
  budget_args=(${(f)"$(.venv/bin/python - "$SUB" <<'PY'
import sys, pathlib, yaml
p = pathlib.Path(sys.argv[1]) / "eval_config.yaml"
ev = (yaml.safe_load(p.read_text()) or {}).get("evaluation", {}) if p.exists() else {}
flags = {"max_tool_calls": "--max-tool-calls", "max_turns": "--max-turns",
         "max_time_minutes": "--max-time-minutes", "timeout_seconds": "--timeout-seconds"}
for k, f in flags.items():
    if ev.get(k) is not None:
        print(f); print(ev[k])
PY
)"})
fi

mkdir -p "$RES"
curl -s "$URL/models" >"$RES/backend_models.json"
echo "backend $URL  limits: ${budget_args[*]:-CLI defaults}" | tee "$RES/run_info.txt"

# Guard: the harness must come from the venv's official install, never from harness_reference/
# (a read-only copy for reading only).
.venv/bin/python - <<'PY' || exit 1
import sys, sysconfig, pathlib, swegemma, adk_submission, adk_eval_core
site = pathlib.Path(sysconfig.get_paths()["purelib"]).resolve()
bad = [m.__name__ for m in (swegemma, adk_submission, adk_eval_core)
       if site not in pathlib.Path(m.__file__).resolve().parents]
if bad:
    sys.exit(f"harness not loaded from {site}: {bad}")
PY

export OPENAI_BASE_URL="$URL" OPENAI_API_KEY=EMPTY
rc=0
.venv/bin/swegemma eval \
  --tasks competition_data/tasks.jsonl --snapshots-dir competition_data/snapshots \
  --submission-dir "$SUB" --results-dir "$RES" \
  --sandbox docker --image swebench-sandbox:official \
  "${budget_args[@]}" "$@" || rc=$?

# Convert this run's traces for the visualizer (viz/<run>/). Runs even if the eval exited non-zero,
# so partial runs can be replayed; a conversion failure only warns and never changes the exit code.
if [[ -z "${NO_VIZ:-}" && -d "$RES/traces" ]]; then
  .venv/bin/python scripts/trace_to_viz.py "$RES" --out "${VIZ_DIR:-viz}" \
    || echo "warning: trace_to_viz.py failed for $RES (eval result unaffected)" >&2
fi
# Per-phase stats: results/<run>/phase_stats.csv and .md (scripts/phase_stats.py). NO_STATS=1 skips;
# a failure only warns and never changes the exit code.
if [[ -z "${NO_STATS:-}" && -d "$RES/traces" ]]; then
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/phase_stats.py "$RES" > /dev/null \
    || echo "warning: phase_stats.py failed for $RES (eval result unaffected)" >&2
fi
# Run summary: results/run_summary.html (scripts/eval/run_summary.py), the one file covering every run;
# read results from there. A failure only warns and never changes the exit code.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval/run_summary.py > /dev/null \
  || echo "warning: run_summary.py failed (eval result unaffected)" >&2
exit $rc
