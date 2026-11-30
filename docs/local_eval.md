# Local evaluation with the official, untouched harness

Nothing in the harness is patched, and the model is served by the competition's own vLLM build on local GPUs.
Run `setup.sh` first (see the top-level README).

## Layout

| path | what |
|---|---|
| `competition_data/` | the competition zip, unpacked as-is (tasks.jsonl, snapshots/, sandbox/, wheels/, graphs/, embeddings/, docker/) |
| `docs/harness_map.html` | flow charts of the official harness (topology incl. LoRA routing, task lifecycle, agent loop, 32k token window, levers/bottlenecks); open in a browser |
| `docs/agent_flow.html` | interactive step-through of one task under the harness (model calls, budget gate, nudges, every loop exit, fallback diff, grading) in 5 scenarios, with source line refs; open in a browser |
| `docs/sandbox_env_and_verify_import.md` | how the sandbox environment is built (newest wheel per package, setup.py fast path), why the old verify.py tested site-packages fastapi instead of `/workspace` (the agent container's pytest.ini uses `--import-mode=importlib`; the grader's doesn't) and the fix, why the setup.py slow path doesn't help, what prompts/skills can and can't control, related Kaggle threads and host statements |
| `local_env/` | corrected local dependencies: `extra_wheels/` (18 wheels the shipped set lacks), `extras.json` (why each, per-task overrides), `task_groups.json`, and the generated `envs/` folders (`scripts/local_env/build_envs.py`) |
| `harness_reference/` | read-only source of swegemma / adk-submission / adk-eval-core extracted from the wheels, for reading only (evals use `.venv`) |
| `official_wheelhouse/` | Kaggle dataset `metric/gemma-4-developer-agent-wheelhouse` (matched the latest version on 2026-11-16) |
| `.venv/` | one env for the official packages: swegemma 0.2.11, adk-submission 0.2.13, adk-eval-core 0.1.0, google-adk 1.36.1, patched vllm 0.19.1, transformers 5.13.1, torch 2.10.0+cu128 |
| `submissions/` | `igor_v2_e4b`, `igor_v2_e2b` = igor_v2 with only `model:` changed; `v0`-`v8` our versions (comment header in each `agent.yaml`); `v9_e4b` = v8's todo + review loop with the reviewer sub-agent named `submit_patch` (the coder's submit and the harness nudges run the review; only the reviewer holds the real tool) and no tool-call syntax in prompts |
| `task_lists/` | `valid47.txt` (gold passes and empty fails in the stock official sandbox), `gradeable_correct_deps.txt` (112 tasks gradeable with correct dependencies), `not_gradeable.txt` (16), `task_validity.csv` (per task), `subset12.txt`. See `docs/task_validity.md` |
| `scripts/` | `serve.py`, `eval.sh`, `eval_fixed.sh`, `trace_to_viz.py`, `viz.sh`, `phase_stats.py` (+ `atif_events.py`, the shared trace reader); `local_env/`; `task_validity/` (gold/empty verification) |
| `results/`, `viz/`, `logs/` | run outputs, converted traces, server logs |
| `docs/knowledge_base.md` | **the knowledge base**: what the project has learned (competition, harness and model facts, every experiment and its outcome, open questions). Read it in the Knowledge base tab of `results/run_summary.html`; add an entry whenever an experiment ends |
| `results/run_summary.html` | **the results page** (the only copy; open in a browser): every run's totals (all / valid47 / valid112, status) and per-task resolved (✓ / · / E) with valid47 / valid112 flags and a row filter. Written by `scripts/eval/run_summary.py` at the end of every eval.sh / eval_fixed.sh; rerun it by hand for in-progress runs |

Model weights come from the shared Hugging Face cache (`google/gemma-4-{E4B,E2B}-it-qat-w4a16-ct`).

## Run

```bash
# 1. serve (E4B on GPU1 = 5070 Ti :8001, E2B on GPU0 = 4070 SUPER :8002; both can run at once)
nohup .venv/bin/python scripts/serve.py e4b --submission submissions/igor_v2_e4b > logs/vllm_e4b.log 2>&1 &
nohup .venv/bin/python scripts/serve.py e2b --submission submissions/igor_v2_e2b > logs/vllm_e2b.log 2>&1 &

# 2. evaluate (about 25 min for 47 tasks at concurrency 4)
scripts/eval.sh e4b submissions/igor_v2_e4b results/igor_v2_e4b_valid47 \
    --task-ids $(cat task_lists/valid47.txt) --concurrency 4 --display quiet

# 2b. or with corrected dependencies (all 112 gradeable tasks meaningful; same harness, per-folder wheels):
scripts/eval_fixed.sh e4b submissions/v6_e4b results/v6_e4b_fixed129 --concurrency 4
#     MODE=gold / MODE=empty run the reference patch / no patch instead (no server needed).
#     Rebuild the folders after changing local_env/: .venv/bin/python scripts/local_env/build_envs.py

# 3. look at the traces in LLM-visualizer (github.com/Magicyu93/LLM-visualizer) -> http://127.0.0.1:8765, Replay -> run -> task
#    eval.sh already converted the run into viz/<run>/ (NO_VIZ=1 skips that); start the viewer once:
scripts/viz.sh                       # also (re)converts all runs in results/, or: scripts/viz.sh results/<run> ...

# 4. results: results/run_summary.html in a browser (refreshed after each eval; live numbers: python3 scripts/eval/run_summary.py)
```

## What is official and what is local

- **Harness:** stock `swegemma eval` from the wheelhouse. The installed files match the wheel RECORD hashes.
- **Sandbox image:** `swebench-sandbox:official`, built unchanged from `competition_data/docker/Dockerfile.sandbox`.
  swegemma copies `sandbox/setup.py` and `wheels/` into it at runtime from next to `tasks.jsonl`.
- **Budget limits:** the public CLI never reads `eval_config.yaml`; the scorer does. `eval.sh` passes the
  submission's limits as the CLI's own flags. `NO_EVAL_CONFIG=1` runs with the CLI defaults (60 min, no tool cap).
- **vLLM command:** built by the official `adk_submission.server.VllmServer` with the scorer's documented
  settings: gemma4 tool and reasoning parsers, max_model_len 32768, gpu_memory_utilization 0.90, LoRA from `adapters/`.
  Local additions are needed to start on 12/16 GB cards and change memory use or kernel choice only:
  `--served-model-name <alias>`, multimodal inputs off, `--max-num-seqs 16`, and inductor combo-kernel
  benchmarking plus compile-time autotune off. Those two clone the 4-5 GiB per-layer embedding table
  into random tensors and run out of memory.
  The scorer runs on 4x L4 with tensor parallelism 4. Kernels and batching differ, so outputs are close
  but not bit-identical.
- **Dependency note:** the wheelhouse's `prometheus-fastapi-instrumentator` 8.1.0 declares starlette>=1, while
  google-adk pins starlette<1. It is installed with `--no-deps`; the resolver's 7.1.0 crashes vLLM's API server.

## Phase stats

`scripts/phase_stats.py results/<run> [results/<run2> ...]` reports where each task's tool calls, time and context
went, phase by phase (locate, plan, execute, check, review, replan, submit, text replies), what a reviewer sub-agent
decided (verify result, verdict, whether it really called submit_patch, verdict vs hidden test), how the task
ended (submitted / stopped / time limit / tool budget / context overflow), and protocol slips (todo list written,
prompt placeholders copied, `old_string not found`, exact repeats, calls ADK rejected for missing arguments).
It writes `results/<run>/phase_stats.csv` (one row per task) and `phase_stats.md`; several runs print side by side;
`--task-ids ...` compares runs on the same tasks (e.g. a smoke test). `eval.sh` / `eval_fixed.sh` run it after
each eval (`NO_STATS=1` skips). Its last row checks the trace's call count against `task_results.jsonl`
(the harness leaves out submit_patch, sub-agent calls, get_status/list_skills, budget-refused and rejected calls;
its count is stale for tasks that overflowed, so those are skipped).

Traces are read through `scripts/atif_events.py`, which pairs calls and results per `extra.author` instead of
trusting ATIF steps: a sub-agent's (AgentTool's) events are recorded in the same trace while the coder's call is
still open, and the ATIF converter appends calls to whatever agent step is still waiting for a result.

## Trace viewer

`trace_to_viz.py` turns swegemma's ATIF traces into the stream-json shape the visualizer replays,
one folder per run and one file per task: `viz/<run>/<task>__PASS|FAIL.jsonl`. With no arguments it
converts every `results/*/` that has `traces/`. `eval.sh` runs it on its own results dir when the eval
ends (even after a non-zero exit, so partial runs show up; `NO_VIZ=1` skips it). Each file has:
- the system prompt and task prompt;
- each model call's reasoning (as thinking), visible text, tool calls and tool results. swegemma returns
  each tool result as one line of JSON. The converter turns it into readable text: a short header (file and
  line range, exit code, or error type), then stdout, file content or diff with real line breaks. Error results
  are flagged as errors, and `budget_warning` shows up as "appended by the harness". The exact JSON the model
  received is kept in the block's `raw_content`;
- per-call prompt tokens as a share of the 32k window;
- the harness's continuation nudges;
- sub-agents (e.g. v8's `reviewer`, v9's reviewer named `submit_patch`, v0's `code_analyzer_agent`) nested under the coder's call that runs them: their
  prompt, calls, results and reply, with the coder's own turns and context counts kept separate;
- how the run ended (for example "context overflow: run ended");
- the hidden-test verdict, the graded patch and the test-output tail.

`viz.sh` converts, then starts the visualizer with `TRACES_DIR=viz`. Its Replay header then shows a **run**
picker (each `viz/<run>/` folder, with its trace count) and a **trace** picker (that run's tasks) instead
of the bundled examples. Switching to Replay re-reads the folder, so after converting a new run, click
Live and then Replay again. You don't need to restart the server. Started without `TRACES_DIR`, the
visualizer shows its examples as before.
