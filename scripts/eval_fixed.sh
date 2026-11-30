#!/usr/bin/env zsh
# Like scripts/eval.sh, but with corrected dependencies: the official, unmodified swegemma harness runs once per
# local_env/envs/<folder> (built by scripts/local_env/build_envs.py) and the results are merged into <results-dir>.
# Both the agent container and the grading container get the folder's wheels. Local evaluation only; the Kaggle
# scorer uses its own wheels. See docs/sandbox_env_and_verify_import.md.
#
# usage: scripts/eval_fixed.sh <e4b|e2b> <submission-dir> <results-dir> [--task-ids ...] [--concurrency N] [swegemma args...]
#   e.g. scripts/eval_fixed.sh e4b submissions/v6_e4b results/v6_e4b_fixed129 --concurrency 4
# MODE=gold or MODE=empty replaces the agent with the reference patch / no patch (no vLLM server needed).
# Rerunning with the same results dir skips folders that are already complete.
# Same as eval.sh: NO_EVAL_CONFIG=1 drops the submission's budget flags, NO_VIZ=1 skips the trace conversion, NO_STATS=1 the phase stats.
set -eu
ROOT=${0:A:h:h}
cd "$ROOT"
SIZE=${1:?e4b|e2b|31b}; SUB=${2:?submission dir}; RES=${3:?results dir}; shift 3
MODE=${MODE:-agent}
case $SIZE in e4b) PORT=8001 ;; e2b) PORT=8002 ;; 31b) PORT=8031 ;; *) echo "unknown size $SIZE" >&2; exit 2 ;; esac  # 31b = scripts/gemini_proxy.py (hosted Gemma 4 31B)
PORT=${PORT_OVERRIDE:-$PORT}
URL="http://127.0.0.1:$PORT/v1"
[[ -f local_env/envs/manifest.json ]] || { echo "no local_env/envs; run: .venv/bin/python scripts/local_env/build_envs.py" >&2; exit 1; }

if [[ $MODE == agent ]]; then
  curl -sf "$URL/models" >/dev/null || { echo "no vLLM server on $URL; start: .venv/bin/python scripts/serve.py $SIZE" >&2; exit 1; }
  alias="gemma-4-$SIZE-it-qat-w4a16-ct"
  # v12+: the root agent.yaml may be a SequentialAgent with no model line, so look in every yaml of the submission
  grep -rq --include='*.yaml' "model: *$alias" "$SUB" || { echo "$SUB declares no model: $alias in its yaml files" >&2; exit 1; }
fi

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
[[ $MODE == agent ]] && curl -s "$URL/models" >"$RES/backend_models.json"
echo "mode $MODE  backend $URL  env local_env/envs  limits: ${budget_args[*]:-CLI defaults}" | tee "$RES/run_info.txt"

# Guard: the harness must come from the venv's official install (same check as eval.sh).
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
.venv/bin/python scripts/local_env/run_folders.py --mode "$MODE" --submission "$SUB" --results "$RES" \
  "${budget_args[@]}" "$@" || rc=$?

if [[ -z "${NO_VIZ:-}" && $MODE == agent && -d "$RES/traces" ]]; then
  .venv/bin/python scripts/trace_to_viz.py "$RES" --out "${VIZ_DIR:-viz}" \
    || echo "warning: trace_to_viz.py failed for $RES (eval result unaffected)" >&2
fi
# Per-phase stats: results/<run>/phase_stats.csv and .md (scripts/phase_stats.py). NO_STATS=1 skips;
# a failure only warns and never changes the exit code.
if [[ -z "${NO_STATS:-}" && $MODE == agent && -d "$RES/traces" ]]; then
  PYTHONDONTWRITEBYTECODE=1 .venv/bin/python scripts/phase_stats.py "$RES" > /dev/null \
    || echo "warning: phase_stats.py failed for $RES (eval result unaffected)" >&2
fi
# Run summary: results/run_summary.html (scripts/eval/run_summary.py), the one file covering every run;
# read results from there. A failure only warns and never changes the exit code.
PYTHONDONTWRITEBYTECODE=1 python3 scripts/eval/run_summary.py > /dev/null \
  || echo "warning: run_summary.py failed (eval result unaffected)" >&2
exit $rc
