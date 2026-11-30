# 31B vs E4B run time, and why the 31B submissions exceeded the runtime

> Update 2026-11-28: experiment 4 (sandbox-fixed build on Kaggle, 50 tasks per model) confirms the fix: 31B solves
> 15/50 vs E4B 7/50 at 1.21x E4B's time per task. See "Experiment 4" below.

Study done 2026-11-27, after `v16_a4_31b` (and earlier `v15_31b`) failed on Kaggle with "exceeded the allowed runtime"
while `v16_a4_e4b` with the same limits (8 min / 100 tool calls per task) finished (score 0.06).

Goal: find the run-time relation between the 31B and the 4B (E4B) model, and a 31B submission config that stays within
the 12 h limit and scores as well as possible.

## TL;DR

- **The timeout is not caused by 31B being slow.** On the scorer's sandbox, v16_a4's helper commands are broken:
  `search` fails at once (no `/workspace`), and `view` hangs until the 240 s command timeout. Every task of both
  models hit that hang, so nearly every task runs to the 8 min cap. Total time is then about N tasks x 8 min,
  whichever model is used.
- On 4x L4, 31B is **2.6-2.8x slower per output token** and **3.7x slower per prompt token** than E4B. Per model call
  it is only **about 2.2x slower** (5.2 s vs 2.4 s) because it writes fewer tokens per call.
- 31B makes more calls per task, mainly because it sometimes gets stuck repeating one identical shell command
  (3 of 8 API tasks, 67-83 repeats).
- Recommended 31B submission: an `anysandbox` build (helpers that work in the subprocess sandbox),
  `max_time_minutes` 5 (worst case 120 x 5 min + start-up ~ 10.3 h), `max_tool_calls` ~100, and a repeat guard for
  identical `run_command` calls.

## Scorer facts used

- 12 h for all tasks including sandbox setup, excluding patch validation; an overrun is not fixed, the whole submission
  is unscored (host, discussion 743964). Tasks run one after another; the host says "we don't support parallel calls".
  Forum estimate: ~120 hidden tasks.
- `max_time_minutes` is a hard wall-clock timeout around the agent, LLM time included
  (`swegemma harness/agent_runner.py:719`). So the worst case is N x (cap + setup) + model load.
- The host's Getting Started notebook (ryanholbrook/getting-started-gemma-4-developer-agent) runs vLLM with tensor
  parallel 4 on 4x L4, max_model_len 32768, `sandbox='subprocess'`, events compaction and context caching.
- Other 31B results for reference: igor_v2 31B (8 min / 28 calls / thinking 4096) finished, 0.12; yiyu0716 31B
  (7.5 min / 100 calls / thinking off) 0.17 (discussion 747696).

## Experiment 1: replay bench on the Gemini API (identical contexts)

The Gemini API has only `gemma-4-31b-it` and `gemma-4-26b-a4b-it`; E4B, E2B and 12B return 404, and thinking budgets
are rejected (thinking there is uncapped). So E4B's side comes from its own traces at the same decision.

- Script: `scripts/v31b/replay_bench.py` (contexts rebuilt from `results/v16_a4_e4b_fixed129` traces with the
  v16_a4_31b system prompt; 20 valid112 tasks x 2 depths: call 2 and call 6-12; temperature 0.2, max_tokens 5120).
  Analysis: `scripts/v31b/analyze_bench.py`. Data: `results/v31b_timing/replay_bench.jsonl`.
- Latency excludes 429 quota waits (proxy `scripts/gemini_proxy.py --log`).

| Model (38 contexts, prompt ~6.1k tokens) | Latency mean / median / p90 | Output tokens per call (incl. thinking) | API decode |
|---|---|---|---|
| gemma-4-31b-it | 5.5 / 4.7 / 10.2 s | 168 (thinking 85) | ~30 tok/s |
| gemma-4-26b-a4b-it | 10.8 / 7.5 / 27.7 s | 462 (thinking 349) | ~43 tok/s |
| E4B (own trace, same context) | - | 572 | - |

Result: on the same context **31B writes 0.29x the tokens E4B writes** (26B-A4B 0.81x). Per call, 31B is not the
expensive part.

## Experiment 2: full agent runs on the Gemini API (8 tasks)

- v16_a4 agent, 90 min cap, 100 calls, local Docker sandbox, model behind the Gemini proxy. Tasks: fastapi_14786,
  rich_3471, requests_6644, rich_3905, fastapi_14463, fastapi_5077, rich_3894, rich_3130.
- Script: `scripts/v31b/full_runs.py`, output `results/v31b_timing/full_runs_summary.json`; runs in
  `results/v31b_timing/full_31b`, `full_26b`. E4B r1/r2 are local vLLM runs of v16_a4 on the same tasks.

| Run | Resolved | Calls / task | Output tokens / task | Output tokens / call |
|---|---|---|---|---|
| 31B (API) | 5/8 | 47.4 | 5,981 | 126 |
| 26B-A4B (API) | 6/8 | 25.2 | 25,010 | 990 |
| E4B r1 (local) | 4/8 | 20.2 | 13,722 | 678 |
| E4B r2 (local) | 4/8 | 11.5 | 4,943 | 430 |

- **31B repetition loops:** rich_3471 repeated one `python3 -c` command 67 times (95 calls), requests_6644 79 times
  (97 calls), rich_3130 83 times (90 calls, never edited). A4's repeat guard only covers its own helpers
  (`view`/`search`), not raw shell commands.
- The other 31B solves landed their edit within calls 6-15.

## Experiment 3: private Kaggle kernel on 4x L4 (the scorer's setup)

- Kernel `<user>/l4-timing-31b-vs-e4b` (private, not a submission), built by `scripts/v31b/kaggle_l4/build.py`
  from `l4_timing_template.py`. It copies the host notebook: same pinned docker image, wheelhouse install, VllmConfig
  (TP 4), EvalConfig (subprocess sandbox, compaction, caching, 240 s command timeout), tasks run one by one.
- Submission: `zips/v16_a4_31b` (thinking on, budget 2048), only the model line changed for E4B. 12 tasks (the 8
  above + httpx_3672, rich_3105, rich_4070, requests_7309), 8 min / 100 calls, 31B first then E4B.
  Also a micro-benchmark per model (600-token decode with thinking off; ~27k-token prefill).
- Version 1 failed (latest image is Python 3.13, wheelhouse is cp312); version 2 pinned the host image and ran
  12,083 s (~3.4 h of GPU quota). GPUs confirmed: 4x NVIDIA L4 (23 GB each).
- Output: `results/v31b_timing/kaggle_l4_out/l4_timing/` (`summary.jsonl`, traces, vLLM logs).

### Start-up and raw speed

| | 31B | E4B | Ratio |
|---|---|---|---|
| Wheel install | 108 s | (once) | |
| vLLM start | 397 s | 287 s | |
| Decode, 600 tokens (2nd run) | 15.3 s = 39 tok/s | 5.5 s = 109 tok/s | 2.8x |
| Prefill, 27.2k tokens | 20.6 s = 1.3k tok/s | 5.6 s = 4.8k tok/s | 3.7x |
| Agent model call (330 / 88 calls, timeouts excluded) | mean 5.2 s, median 2.8 s | mean 2.4 s, median 2.1 s | 2.2x |
| Fit of call time | 0.36 s + tokens / 36 tok/s | 0.08 s + tokens / 93 tok/s | 2.6x per token |
| Output tokens per call | mean 176, median 89 | mean 220, median 190 | |
| Sandbox setup + verification per task | ~3 s | ~3 s | |

### Per task

| Task | 31B resolved / time / tool calls | E4B resolved / time / tool calls |
|---|---|---|
| fastapi_14786 | yes / 311 s / 20 | no / 482 s (cap) / 7 |
| rich_3471 | no / 483 s (cap) / 40 | no / 481 s (cap) / 9 |
| requests_6644 | no / 482 s (cap) / 9 | no / 481 s (cap) / 7 |
| rich_3905 | no / 483 s (cap) / 65 | yes / 294 s / 13 |
| fastapi_14463 | no / 488 s (cap) / 4 | no / 481 s (cap) / 4 |
| fastapi_5077 | no / 489 s (cap) / 15 | no / 481 s (cap) / 7 |
| rich_3894 | yes / 405 s / 19 | no / 481 s (cap) / 4 |
| rich_3130 | no / 483 s (cap) / 36 | no / 481 s (cap) / 12 |
| httpx_3672 | no / 481 s (cap) / 10 | no / 481 s (cap) / 6 |
| rich_3105 | no / 483 s (cap) / 23 | no / 481 s (cap) / 6 |
| rich_4070 | no / 483 s (cap) / 4 | no / 481 s (cap) / 13 |
| requests_7309 | no / 482 s (cap) / 89 | no / 481 s (cap) / 10 |
| **Total** | **2/12, 10 hit the cap** | **1/12, 11 hit the cap** |

### Why the tasks ran to the cap

| | 31B | E4B |
|---|---|---|
| `view` calls | 20 | 23 |
| `view` calls that hung until the 240 s timeout | 15 (at least one in every task) | 23 (every task) |
| `search` calls, all failed with `FileNotFoundError: '/workspace'` | 8 | 45 |

The model calls themselves took ~2-5 s; the time went into `view` hangs (two hangs = 8 min). v16_a4's helpers
(`swe.py`) hardcode `/workspace` and are installed into `/usr/local/bin`. The subprocess sandbox rewrites those paths
only in the shell command line, not inside scripts (see `sandbox-mode-paths` notes). `search` reaches `swe.py` and fails
on `os.chdir('/workspace')`. Why `view` hangs instead of failing is not verified; most likely the system's vim `view`
runs instead of the helper and waits for a terminal. The `anysandbox` builds (v24h6 and later) find the sandbox's own
workspace and install the helpers into its `venv/bin`, which is first on PATH.

## Projection: 31B with working helpers

The 31B API traces (experiment 2) replayed on the L4 call-time fit (0.36 s + tokens / 36 tok/s, plus 1 s per tool
command, +3 s setup per task, 510 s start-up). This is an estimate; slow test commands would add time.

| Cap (minutes / tool calls) | Mean task | 120 tasks | 90 tasks | 31B solves kept |
|---|---|---|---|---|
| 4-8 / 30 | 81 s | 2.8 h | 2.2 h | 4/5 |
| 4-8 / 40 | 92 s | 3.2 h | 2.5 h | 4/5 |
| 4 / 100 | 140 s | 4.8 h | 3.6 h | 4/5 |
| 5-8 / 100 | 153 s | 5.2 h | 4.0 h | 5/5 |

The solve lost at 30-40 calls is requests_6644, whose edit came after its 79-repeat loop (~call 94, ~248 s on L4).

## Conclusions

1. **Run-time relation (4x L4, vLLM TP 4):** 31B is 2.6-2.8x slower per output token, 3.7x slower per prompt token,
   about 2.2x slower per model call, and takes ~110 s longer to load. Per task it can be more, because it makes more
   calls (47 vs 12-20 per task in the API runs), mostly through repetition loops.
2. **The 31B submissions did not time out because of 31B's speed.** With v16_a4's helpers broken in the subprocess
   sandbox, almost every task of either model runs to the 8 min cap, so the run takes about N x 8 min. E4B's
   v16_a4 run happened to finish; 31B's did not. If E4B also ran nearly every task to the cap, it could only finish if
   the hidden set is ~90 tasks or fewer rather than 120 (an inference, not confirmed).
3. **The same bug likely explains the low public scores** (v16_a4_e4b 0.06 on Kaggle vs ~17/112 locally; 1/12 for E4B
   in the kernel).
4. **Recommended 31B submission:**
   - an `anysandbox` build (v24h6 or later, e.g. a 31B variant of v24i6 / v24j6, or v16_a4 with the path fix ported),
     checked with the local subprocess emulation before packaging;
   - `max_time_minutes` 5: even if every one of 120 tasks hit the cap, 120 x 5 min + start-up ~ 10.3 h. 6 min would
     exceed 12 h in that worst case; 7 min fits only if the set is ~90 tasks;
   - `max_tool_calls` ~100: caps of 30-40 lost a solve in the projection; the time cap already bounds the loops;
   - a guard against identical repeated `run_command` calls, to rescue looping tasks (score, not run time);
   - thinking unchanged: with thinking on, 31B's output on L4 was 176 tokens per call on average.
5. **Possible next step (needs the user's go-ahead, uses GPU quota):** rerun the Kaggle timing kernel with the fixed
   31B build (~1-1.5 h) to confirm the helpers work on Kaggle and measure the real per-task time before submitting.

## Experiment 4: Kaggle kernels with the sandbox-fixed build (v24i5), 50 tasks per model

Run 2026-11-27 22:47 to 2026-11-28 02:18 at the user's request: does the `anysandbox` fix work on Kaggle, and how do
31B and E4B compare in run time with working helpers.

- Build: `submissions/v24i5_e4b` = v24i6's options with a 5-minute session
  (`scripts/v25/build.py v24i5_e4b 2 1 90 skipslow time=5 anysandbox`): two attempts in parallel (3m30s each) and a
  picker (90 s). Its `eval_config.yaml`: 5 min, 100 tool calls, 240 s command timeout, 200 turns; the kernel reads
  these from the submission like the host notebook. The 31B kernel uses the same build with only the model lines
  changed.
- Two private kernels, one per model, running at the same time: `<user>/l4-v24i5-e4b`,
  `<user>/l4-v24i5-31b`. Same setup as experiment 3 (host image, 4x L4, TP 4, subprocess sandbox, compaction
  and caching, tasks one after another). 50 tasks (`results/v31b_timing/kaggle_v24i5/tasks.txt`): the 12 from
  experiment 3 + 38 random valid112 tasks (seed 23); 29 fastapi, 17 rich, 3 requests, 1 httpx.
- Guards: stop a model if its helpers fail in 3 of the first 4 tasks (did not trigger); no new task after 10 h.
- Kernel time: E4B 10,356 s (2.9 h), 31B 12,536 s (3.5 h). Output: `results/v31b_timing/kaggle_v24i5/out_<model>/`.

### The sandbox fix works on Kaggle

| | v16_a4 (experiment 3) | v24i5 E4B | v24i5 31B |
|---|---|---|---|
| Helper calls (v16: `view` + `search`; v24i5: all helpers) | 96 (both models) | 961 | 1,024 |
| Helper calls failing on the sandbox path or timing out | all 53 `search`, 38 of 43 `view` | 0 | 0 (1 flagged = a real "no such file") |
| Command timeouts (240 s) | 38 | 0 | 0 |

### Results

| | E4B | 31B |
|---|---|---|
| Solved | **7/50** | **15/50** (includes all 7 of E4B's) |
| Mean / median task time | 198 s / 185 s | 240 s / 248 s |
| Tasks at the 5-min limit (>= 290 s) | 8 | 16 |
| Mean time of a solved task (max) | 157 s (280 s) | 215 s (305 s) |
| Tool calls / model calls per task | 31.5 / 35.3 | 30.7 / 33.7 |
| Output tokens per call, mean / median | 600 / 333 | 330 / 130 |
| Step time per agent, mean / median | 8.8 s / 5.2 s | 11.9 s / 5.1 s |
| Largest identical-call repeat in a task (median / max) | 3 / 14 | 2 / 5 |
| Sessions crashed (ADK error) | 0 | 3 |
| vLLM start / install | 329 s / 95 s | 355 s / 98 s |

- **Run time: 31B takes 1.21x E4B's time per task** (ratio of sums; per-task median also 1.2x). Much less than the
  2.2x per call, because the 5-minute cap and the helpers bound both models, and 31B writes fewer tokens.
- Projection for 120 tasks: E4B ~ 120 x 198 s + 7 min ~ 6.7 h; 31B ~ 120 x 240 s + 9 min ~ 8.2 h. Worst case (every task
  at the cap, ~305 s) ~ 10.3 h for either.
- On the 12 tasks of experiment 3: 31B 2/12 (v16_a4, 8 min, mean 463 s) -> 5/12 (v24i5, 5 min, mean 239 s);
  E4B 1/12 -> 4/12 (465 s -> 206 s).
- Kaggle now matches local: local v24i6 E4B runs (6 min, Docker) solve 8-10 of these 50 tasks (5 runs), v24j6 8-10;
  Kaggle E4B at 5 min solved 7.
- **31B's repetition loops are gone with this build** (max 5 identical calls in a task vs 67-83 with v16_a4 on the
  API): the attempts' own time/command limits and the helper outputs keep it moving.
- Solved by 31B only: fastapi_13537, fastapi_14372, fastapi_9555, fastapi_9753, rich_3043, rich_3470, rich_3521,
  rich_3894. Solved by both: fastapi_14458, fastapi_14463, fastapi_14786, fastapi_14794, fastapi_9425, requests_6644,
  rich_3905.

### New problem: compaction crashes with parallel attempts (31B, 3/50)

fastapi_15280, fastapi_11355, rich_4076 ended with `Sandbox execution error: unhandled errors in a TaskGroup`; the
kernel log shows the ADK cause: `ValueError: No function call event found for function responses ids: {...}`. The
harness then found no patch ("completed without explicit submit_patch call and no working tree modifications"), even
in rich_4076, where attempt 1 had landed an edit and its tests passed.

All three happened just after the prompt passed the host's compaction threshold (`token_threshold=14336`; prompts
14.6k-15.4k). Compaction does fire on Kaggle (prompt size drops sharply afterwards): in 11 E4B tasks (no crash) and
6 31B tasks (3 crashed). Locally it never fires, because local evals run without a compaction config, so this can only
be seen on Kaggle. Most likely ADK's compaction summarises away a function call of one parallel attempt while its
response is still pending (not verified). Ideas, untested: keep attempts' prompts below ~14k (shorter `view` ranges,
fewer lines in helper outputs), or a single-attempt variant for 31B.

### Conclusions from experiment 4

1. The `anysandbox` fix works on the real scorer: 0 helper failures and 0 command timeouts in ~2,000 helper calls.
2. With working helpers and a 5-minute cap, 31B takes ~1.2x E4B's time per task and fits 12 h even in the worst case
   (~10.3 h for 120 tasks all at the cap).
3. 31B solves about twice as many tasks as E4B (15 vs 7 of 50) and loses none of E4B's solves.
4. Recommended submission: **v24i5 with the 31B model** (`max_time_minutes` 5). 5.5 min would still fit the worst
   case for 120 tasks (~11.4 h) and could recover some of the 16 tasks that hit the limit; 6 min would not fit the
   worst case (~12.4 h). Fixing the compaction crash is worth up to ~3 tasks in 50.

## Files

- Scripts: `scripts/v31b/` (`replay_bench.py`, `analyze_bench.py`, `full_runs.py`, `trace_timing.py`,
  `simulate_caps.py`, `kaggle_l4/build.py`, `kaggle_l4/l4_timing_template.py`), `scripts/gemini_proxy.py --log`.
- Data: `results/v31b_timing/` (`kaggle_v24i5/`, `replay_bench.jsonl`, `full_runs_summary.json`, `full_31b/`, `full_26b/`,
  `proxy_*.jsonl`, `kaggle_l4_out/`, `kaggle_l4_status.log`).
