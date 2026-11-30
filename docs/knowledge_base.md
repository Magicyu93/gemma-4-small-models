# Knowledge base

<!--
The project's knowledge base. scripts/eval/run_summary.py (through scripts/eval/kb.py) turns this file into the
"Knowledge base" tab of results/run_summary.html. Edit this file, then run: python3 scripts/eval/run_summary.py

Format
  ## Section title            one section; text before its first entry is the section's introduction
  ### [tag] Entry title       one entry. Tags: rule, fact, works, neutral, dead end, open
  ### [tag!] Entry title      the same, with its details unfolded from the start (for an entry that is mostly a table)
  first paragraph             the takeaway, always visible on the page
  everything after it         details and evidence (folded on the page)
  Source: ...                 where the evidence lives (docs, scripts, results folders, date)

Inline: `code`, **bold**, [text](path from the repository root, or http...).
Live scores (follow the page's task-set selector, never typed by hand):
  {run:NAME}                  resolved / tasks of one run, e.g. {run:v15_e4b_fixed129}
  {runs:NAME}                 every complete run NAME, NAME_r1, NAME_r2, ... and their mean
Numbers typed in the text are on valid 112, fixed env, unless the sentence says otherwise.
-->

## Start here

What the project is, where it stands, and the vocabulary used on every other tab. Scores shown with a dotted underline are live: they are counted from the runs on this page and follow the task-set selector at the top. Numbers written in the text were measured on the 112 gradeable tasks in the fixed environment unless the sentence says otherwise.

### [fact] What this project is

A Gemma 4 small-model (E4B, sometimes E2B) software-engineering agent for the Kaggle "Gemma 4 Developer Agent" competition, evaluated locally with the official, unmodified harness.

- A task is a repository snapshot plus an issue statement. The agent edits the code; the grader applies the patch and runs hidden test files. A task is resolved when all of them pass.
- A submission is a folder (`agent.yaml`, prompts, skills, `eval_config.yaml`). Nothing in the harness can be changed: the design space is prompts, the agent structure, tool choice, skill scripts and limits.
- 129 public tasks from fastapi, rich, requests and httpx. The hidden test is about 120 tasks from other, private repositories.
- Deadline: 2026-12-02 23:59 UTC. The small-model prize needs the build to be one of the two final selections.
- The 31B model work lives in the sibling project `../gemma-4-developer-agent`; this project only borrows 31B for runtime studies.

Source: `README.md`, `docs/rl_lora_plan.md`.

### [fact] Where things stand (2026-11-28)

The best design is v24: two attempts run in parallel, each in its own copy of the repository, and one patch is handed in. It resolves about 19 of 112 tasks per run against about 16 for every single-attempt design.

- Single-attempt designs from v4 to v23 all land between 12 and 17 of 112, whatever their structure.
- Two-attempt builds, 6-minute limit: picker family (v24f6, v24h6, v24i6) mean 19.5 over 10 runs; self-submit family (v24j6, v24j6b, v24m6) mean 18.5 over 10 runs with 22-40% less run time.
- On Kaggle: v24i6_e4b, the first submission whose helper commands work in Kaggle's sandbox mode, scored 0.06 on the public leaderboard (read 2026-11-28 19:50 UTC), the same as v16_a4_e4b. v24i5 with the 31B model scored 0.10 (6 of 58 tasks), one task below igor_v2 with 31B and four below the median team.
- Earlier E4B submissions scored 0.03-0.08 on the public leaderboard, far below their local 12-16%.
- Everything tried since v24 (search output, view size, line-range edits, submit rules, a locate agent followed by a fix agent) scored the same within noise or lower.

Source: this page (Runs tab), `docs/swe_agent_search_experiments.md` section 8.

### [rule] The six lessons that decide most design choices

Read these before proposing a new design; each has its own entry further down.

1. **The plateau is real.** One agent, a pipeline of agents, a reviewer, a planner, a restart: all score 14-17 of 112. A single run moves by about 6 tasks from chance, so small differences mean nothing without replicates.
2. **Only a second attempt moved the score** (+3 tasks). The gain is rescue of a derailed attempt, not a better fix.
3. **There is no trustworthy "my fix works" signal.** Existing tests, agent-written tests and probe scripts all fail to separate good patches from bad ones, so loops built on them do not help.
4. **E4B acts on the last line of its latest tool result, not on the prompt.** Steering goes into tool output; gates must be mechanical.
5. **Past about 10k prompt tokens E4B repeats itself.** Short outputs and short histories matter more than extra information.
6. **Kaggle scores in a different sandbox mode and on other repositories.** Every build must use the `anysandbox` option, and local gains (mostly on fastapi) may not carry over.

### [fact!] Glossary

The terms used across the page.

| Term | Meaning |
|---|---|
| E4B, E2B, 31B | Gemma 4 model sizes. E4B is the main small model here (`gemma-4-e4b-it-qat-w4a16-ct`) |
| gold patch | the task's reference fix (from `competition_data/tasks.jsonl`) |
| hidden tests | the test files the grader runs; the agent never sees them |
| valid 112 | tasks whose gold patch passes and empty patch fails once dependencies are corrected (`task_lists/gradeable_correct_deps.txt`) |
| valid 47 | the same rule in the stock sandbox as shipped (`task_lists/valid47.txt`) |
| fixed env | local runs with corrected dependencies (`scripts/eval_fixed.sh`, `local_env/envs/`); the set to compare runs on |
| stock env | the sandbox exactly as shipped (`scripts/eval.sh`); only valid 47 means anything there |
| full run | all 129 tasks, about 3 hours on one GPU at concurrency 4 |
| smoke | a few tasks to check mechanics, not a score |
| bench24 | the 24 tasks that any of 7 recent runs solved; a 20-minute comparison on both GPUs |
| replay rig | re-asks the model for one decision of a real trace under a changed prompt or tool result, without a sandbox |
| A0 to A6 | the v16 ladder: one change per step on a single agent; A4 is the best single-attempt build |
| attempt, picker | in v24, one of the parallel agents working in its own copy; the agent that chooses between their patches |
| self-submit | v24j builds: an attempt calls `submit_patch` itself; the first to finish ends the task |
| nudge | the harness's "continue" message after a text-only reply; three in a row end the task |
| helper commands | `search`, `view`, `tests`, `review`, `repro`: shell commands installed by the `setup` skill script (`swe.py`) |
| failed stage | the first pipeline stage a task failed at: RETRIEVE (gold file never shown), NO-EDIT, LOCALIZE (edits aimed elsewhere), APPLY (edit did not land), FIX (right place, wrong fix) |
| GPU0, GPU1 | RTX 4070 SUPER 12 GB (port 8003, slower) and RTX 5070 Ti 16 GB (port 8001) |

### [rule] How to keep this knowledge base useful

Add an entry when an experiment ends, and state the result as the title.

- One finding per entry. First paragraph: the takeaway. Then the numbers with their denominator, and where the evidence is.
- Tag it: `rule` (what to do), `fact` (verified property of the harness, tasks or model), `works`, `neutral` (tested, no difference), `dead end` (do not retry without new evidence), `open`.
- Never type a run's score: write `{run:NAME}` or `{runs:NAME}` so it is counted from the data.
- Source file: `docs/knowledge_base.md`. Regenerate the page with `python3 scripts/eval/run_summary.py`.

## Competition and scoring

What the scorer does, what it rejects, and what has been submitted.

### [fact] The scorer runs tasks one after another inside a 12-hour budget

A submission whose total run exceeds 12 hours gets no score at all, so the per-task time limit is a deployment decision.

- The 12 hours cover all tasks including sandbox setup, excluding patch validation. The host confirmed overruns are not scored and that calls are not run in parallel.
- Per-task limits (minutes, tool calls, turns) come from the submission's own `eval_config.yaml`. `max_time_minutes` is a hard wall-clock limit around the agent, model time included.
- Worst case total = tasks x (limit + setup) + model load. With about 120 tasks: 5 minutes gives about 10.3 h, 5.5 minutes about 11.4 h, 8 minutes does not fit if most tasks run to the limit.
- Measured on Kaggle hardware: setup and verification about 3 s per task, install 108 s, model start 287 s (E4B) and 397 s (31B).

Source: `docs/31b_runtime_study.md`, Kaggle discussion 743964.

### [fact] Kaggle scores in the no-Docker "subprocess" sandbox, which rewrites paths only in shell command lines

Helper scripts that hardcode `/workspace`, `/tmp` or `/usr/local/bin` lose their search and view commands on Kaggle. Every build from v16 to v24g had this problem; the `anysandbox` build option fixes it.

- The mode gives each task a folder with `workspace`, `tmp`, `wheels`, `venv` and rewrites the standard paths in the command string only. Inside a script nothing is rewritten.
- Confirmed on Kaggle (private kernel with the host notebook's setup, 2026-11-27): with v16_a4, `search` fails with no `/workspace` and `view` hangs until the 240 s command timeout, so every task runs to its time limit.
- This explains the runtime overruns of the 31B submissions and is one likely cause of the low public scores of v16_a4.
- Fix: scripts find their folders from `TMPDIR` at run time (`scripts/v25/sandbox_paths.py`). On Kaggle, v24i5 made about 2,000 helper calls with no failure.
- In this mode a task also sees the host's Python packages, and the harness runs on Python 3.12.

Source: `docs/31b_runtime_study.md`, `results/subproc_emul/`, `results/v31b_timing/`.

### [rule] Check a build in the subprocess emulation before packaging it

Any new build must use `anysandbox` and pass the no-Docker emulation, because the Docker sandbox used locally hides path problems.

- Emulation: the harness runs as root in a container with `--sandbox subprocess` (`scripts/task_validity/probe_check.py eval ... --sandbox subprocess`).
- For graded emulation, pytest and its dependencies are supplied as a host package folder (`results/subproc_emul/hostpkgs/site-packages`). Gold patches resolve 4 of 4 rich tasks there.
- A graded emulation of v24i6 and v23 on 39 rich tasks was still running on 2026-11-28; interim numbers are in `docs/swe_agent_search_experiments.md` section 8.2.

Source: `results/subproc_emul/`, `scripts/v25/sandbox_paths.py`.

### [rule] Pre-upload checklist

A failed upload costs the day's only slot and returns no traceback, so check these every time.

1. Every `model:` line in the zip ends in `-qat-w4a16-ct` and only one model appears (`unzip -p submission.zip agent.yaml`). The bare `gemma-4-e4b-it` alias fails the host notebook's allowed-names check.
2. No `__pycache__` or `.pyc` anywhere (`find submissions/<name> -name __pycache__`). The validator rejects the whole submission and every task fails in about 8 s.
3. The host-notebook replica passes: `scripts/check_hostnb.py <unzipped-dir> <zip>`.
4. A Docker smoke of the zip itself (6 tasks) and the no-Docker emulation both work; then write `zips/<name>/SMOKE_OK`.
5. The build used `anysandbox`, and its time limit fits the 12-hour budget.
6. Only one submission can be pending per team and one per UTC day: `scripts/scheduled_submit.sh` waits for the pending run and checks all gates. Upload only with the user's approval for that build.

Source: `scripts/scheduled_submit.sh`, `scripts/check_hostnb.py`, `logs/scheduled_submit.log`.

### [fact!] Submission log and public scores

E4B builds scored 0.03 to 0.08 on the public leaderboard whatever their local score; the first two 31B uploads ran out of time, and the third (v24i5) scored 0.10.

| Uploaded (UTC) | Ref | Build | Public score | Note |
|---|---|---|---|---|
| 2026-11-18 | 58493962 | v7_e4b | error | zip declared the bare model name |
| 2026-11-18 | 58538972 | v7_e4b, corrected name | 0.03 | |
| 2026-11-20 | 58601327 | v12_e4b | 0.05 | |
| 2026-11-21 | 58648244 | v13_e4b | 0.08 | |
| 2026-11-22 | 58725833 | v15_e4b | 0.06 | best local single run at the time |
| 2026-11-23 | 58790487 | v15 with 31B | none | exceeded the allowed runtime |
| 2026-11-25 | 58859021 | v16_a4_e4b | 0.06 | helpers broken in Kaggle's sandbox mode |
| 2026-11-26 | 58930476 | v16_a4 with 31B | none | exceeded the allowed runtime |
| 2026-11-27 | 58998943 | v24i6_e4b | 0.06 | first build with working helpers on Kaggle; finished inside the runtime limit with a 6-minute cap |
| 2026-11-28 | 59065077 | v24i5 with 31B | 0.10 | 6 of 58 tasks; finished inside the runtime limit with a 5-minute cap; below igor_v2 with 31B (0.12, 7 tasks) |
| 2026-11-30 | 59139761 | v24i6 with 31B | pending on 2026-11-30 04:52 | the scored v24i6_e4b files with only the model lines changed; 6-minute limit (expected 9 to 9.5 h; over 12 h only if nearly every task runs to the limit) |

- For reference, igor_v2 with 31B (the other project) scored 0.12.
- The public score is solved tasks out of 58, cut to two decimals (0.06 = 4, 0.08 = 5, 0.10 = 6, 0.12 = 7, 0.17 = 10, 0.24 = 14): the leaderboard has exactly these 15 values.
- Public leaderboard on 2026-11-30 04:12 UTC, 7,092 teams, best score per team: median 0.17 (10 tasks), 77% of teams at 0.12 or more, 20 teams tied at the top with 0.24 (14 tasks). The bell around 10 tasks is what many teams running the same public notebooks look like (igor_v2 is one of them: "Budget-Aware Coding Agent v2"; another is titled "LB 0.22, 3 tweaks, 40 tool calls, no training").
- The host's small-model leaderboard (notebook `ryanholbrook/gemma-4-developer-agent-small-model-leaderboard`, file `leaderboard.csv`, read 2026-11-30): 1,650 teams, top 0.12 (2 teams), 0.10 (38 teams), 0.08 (212 teams). We are at 0.08 (v13), rank 204, inside that tie: two tasks from the top.
- An E4B submission took about 29 hours from upload to score.
- Read errors through the Kaggle Python API field `error_description`; the CLI's CSV leaves it out.

Source: `logs/scheduled_submit.log`, `zips/`.

### [fact] Working helpers did not raise the public score: the gap is mostly the other repositories

v24i6, whose helper commands work in Kaggle's sandbox mode, scored 0.06, the same as v16_a4_e4b with broken helpers. The sandbox problem costs time and tool calls, not solved tasks.

- How the score was to be read (written before it came in): clearly above 0.08 would confirm the sandbox explanation; a score in the old range means the gap is mostly the different repositories. It came in at 0.06.
- The same from the graded emulation of that mode on the 39 valid rich tasks of the main rich folder (one full run each): v24i6 resolved 4 (Docker mode: 6, 7, 6, 9), mean task 284 s, 1 of 1,268 helper calls broken; v23 with fixed paths resolved 4 (Docker mode: 7), mean task 412 s, 24 sessions at its 8-minute limit, 1,623 of 2,196 helper calls (74%) answered "No file ... under /workspace". A second run stopped at two thirds gave 3 of 27 and 2 of 25.
- The local gain of two attempts (16.0 to 19.5 of 112) is below what the 58 public tasks can show: one task is 1.7 points and 0.06 is three or four tasks.
- Still unknown: whether the scorer's dependency cache has the same gaps as the public `wheels/` folder. If it does, only about a third of tasks like ours could be won there by anyone.
- Keep the `anysandbox` option anyway: it removes the wasted calls and the 240 s hangs that made earlier builds run every task to its limit.

Source: `docs/swe_agent_search_experiments.md` sections 8.1 and 8.2, `results/subproc_emul/rich39_*`, `docs/task_validity.md`.

### [fact] 31B on Kaggle hardware is 1.2x slower per task than E4B and solves about twice as much

With a sandbox-fixed build and a 5-minute limit, 31B fits the 12-hour budget.

- Private Kaggle kernels on 4x L4, v24i5, 50 tasks each: 31B {run:kaggle_l4_v24i5_31b}, E4B {run:kaggle_l4_v24i5_e4b} (31B's solved tasks include all of E4B's). Mean task 240 s against 198 s; projected 8.2 h against 6.7 h for 120 tasks.
- igor_v2 with 31B in the same kernel setup on the same 50 tasks (2026-11-30, its own limits: 8 minutes, 28 calls): {run:kaggle_l4_igor_v2_31b}, tied with v24i5 31B (13 solved tasks shared, 2 different each way). Mean task 289 s against 240 s; 21 tasks used all 28 calls, 8 hit the 8-minute limit, no compaction crashes (one agent). This kernel saved patches.
- On the same 50 tasks, local v24i6 E4B runs (Docker sandbox, 6-minute limit) solve {run:v24i6_e4b_fixed129_r1}, {run:v24i6_e4b_fixed129_r2}, {run:v24i6_e4b_fixed129_r3}, {run:v24i6_e4b_fixed129_r4}; pick the Kaggle 50 task set on this page to compare. The Kaggle kernels did not save patches, so their unsolved tasks show as UNGRADED.
- Raw speed on L4: decoding 36-39 tokens/s (31B) against 93-109 (E4B); prompt processing 1.3k against 4.8k tokens/s. 31B writes fewer tokens per step, which is why the per-task gap is small.
- The earlier 31B timeouts were not model speed: broken helpers made every task run to the 8-minute limit.
- 31B cannot be served on the local GPUs. The hosted Gemini API accepts only about 16k input tokens a minute for it and ignores the thinking budget, so it gives a mechanics check, not a score.

Source: `docs/31b_runtime_study.md`, `scripts/v31b/`, `results/v31b_timing/`.

### [fact] Kaggle compacts the context at 14,336 prompt tokens, for both attempts at once

About a quarter of sessions reach the threshold. A compaction replaces the history of both parallel attempts with one summary; each attempt then runs setup again and starts over. For E4B this costs no solved tasks: {runs:v24i6kc_e4b_fixed129} with compaction against {runs:v24i6_e4b_fixed129} without.

- The host notebook sets `EventsCompactionConfig(compaction_interval=15, overlap_size=2, token_threshold=14336, event_retention_size=5)`. Local evaluations ran without it until 2026-11-28.
- The trigger is the latest prompt size of any agent. The summary event has author `user` and no branch, so every agent sees it; the summariser reads the mixed events of both attempts.
- How often: 24% of valid sessions of v24i6 locally (4 runs), 16 of 50 tasks in the Kaggle-kernel E4B run, 11 of 50 with 31B. Sessions that reach it resolve about half as often as the rest (9 of 106 against 17% overall), so little is at stake there.
- Run it locally: `results/full_run_kc.sh <submission> <label> <port>` (wrapper `scripts/local_env/compact_eval.py`, switch `SWE_KAGGLE_COMPACTION=1`). Results folders are named `<build>kc_e4b_fixed129_<label>`.
- With compaction on, the context-overflow error disappears (0 sessions against 8-12 error lines per run without).
- The helper cannot keep an attempt below the threshold by itself: an estimate from its own output misses the `edit_file` traffic (median error 600 tokens), and a cap at 9,000-10,000 estimated tokens still leaves a third to half of the crossings. A locate-then-fix split (v26) reaches the threshold in 1% of sessions.

Source: `results/v31b_timing/kaggle_v24i5`, `scripts/v27/ctx_calibrate.py`, runs `v24i6kc_*`.

### [dead end] Fixing the compaction crash from inside the submission

Compaction and parallel attempts do not fit together in ADK, and nothing a submission can set removes the crash. Letting the attempts keep the default history setting (build option `fullhistory`, v27) looked like a fix in a model-free reproduction and was not one in real runs: {runs:v27i6kc_e4b_fixed129} with 3 and 1 crashed sessions, against {runs:v24i6kc_e4b_fixed129} with 2 and 0.

- The error: `ValueError: No function call event found for function responses ids`, shown by the harness as "Sandbox execution error: unhandled errors in a TaskGroup". Size: 3 of 50 tasks with 31B in the Kaggle-kernel run (none had a patch graded), 0 of 50 with E4B there; locally with compaction on, 0-3 sessions per full E4B run, most of them with a patch graded through the fallback diff.
- Path 1, only with `include_contents: none`: the prompt is built from the latest `user` event on, and the compaction summary is such an event. A summary appended between an attempt's tool call and the tool's result leaves the result without its call.
- Path 2, with any history setting: a model event carries the time its model call started, and events are dropped from the prompt when their time lies inside a compaction's range. A call whose model request began before the other attempt's compaction range ended is dropped although it was never summarised; its result then has no call. Long model calls make this more likely, which fits 31B crashing more than E4B.
- Model-free reproduction (`scripts/v27/compaction_repro.py`): a single attempt never crashes, compaction off never crashes, two attempts crash in 5-33% of sessions depending on the timings. With uniform short model times it shows almost only path 1, which is why it overrated the `fullhistory` change. With 15% of model calls taking eight times longer (`tail=8`, like a long thinking pass), default history crashes in 12 of 40 sessions and `include_contents: none` in 7 of 40, and the event dump shows path 2 exactly: a call stamped before the compaction range's end, appended after it.
- A context budget in the helper does not work either: its estimate of the prompt from its own output is off by 600 tokens in the median and 1,400 at the 90th percentile. On the Kaggle-kernel traces a cap at 10,000 estimated tokens stops 20 of 100 attempts of 31B, loses one solved task and still leaves 4 of the 10 sessions that reach the threshold.
- What is left: a single attempt (no crash, without the two-attempt gain), or accepting the loss. For E4B the loss is below one task per run.

Source: `scripts/v27/compaction_repro.py`, `scripts/v27/ctx_calibrate.py`, runs `v24i6kc_*` and `v27i6kc_*`, `docs/31b_runtime_study.md` (experiment 4).

### [fact] Nobody has shown a LoRA for E4B that beats the base model beyond noise

A fine-tuning plan was written but not started; the reported attempts by other teams did not pay off.

- As of 2026-11-19, no team reported an E4B adapter (supervised, distillation, reinforcement) above base beyond noise. Adapters decode 10-25% slower, which costs tasks through timeouts.
- The scorer's vLLM accepts LoRA only on the language model's attention and MLP projection weights; no DoRA, no bias, no extra saved modules.
- Any adapter must be judged on tasks from other repositories against the measured run-to-run spread of the base model.

Source: `docs/rl_lora_plan.md`.

## Tasks

What the 129 public tasks are, which can be graded, and which the model can solve at all.

### [fact] 112 of the 129 tasks can be graded; only 47 in the sandbox as shipped

The stock sandbox installs the newest wheel of every package, which breaks most fastapi and requests tasks, so local scoring uses corrected dependencies.

| Repository | Tasks | Stock sandbox | Corrected dependencies | Never |
|---|---|---|---|---|
| fastapi | 67 | 9 | 60 | 6 |
| rich | 48 | 38 | 46 | 2 |
| requests | 13 | 0 | 5 | 8 |
| httpx | 1 | 0 | 1 | 0 |

- Why the stock sandbox loses 65 tasks: Starlette is always 1.6.0 (older fastapi fails), `inline_snapshot` and `dirty_equals` are missing, `pytest_httpbin` is never installed, the installed httpx shadows the snapshot, and rich render tests need the Pygments version of their time.
- The fixed environment (`local_env/`, 18 extra wheels, one folder per dependency group) makes the gold patch pass on all 112 in both the agent's and the grader's container.
- One fastapi task of the stock 9 (fastapi_14851) passes with an empty patch once dependencies are right, so it is in valid 47 and not in valid 112.

Source: `docs/task_validity.md`, `task_lists/task_validity.csv`, `docs/sandbox_env_and_verify_import.md`.

### [fact] 16 tasks can never be graded, for anyone

They fail because of the harness itself, not because of dependencies.

- 8 requests tasks: the sandbox has no network, so connection-timeout tests get "network unreachable".
- 3 fastapi tasks: async tests need the anyio plugin, which the harness always switches off.
- 2 tasks: the required test is skipped on this Python version, and a skipped test does not count as passing.
- 1 task: an existing test expects an error message that changed in Python 3.13.
- 2 tasks (fastapi_14077, fastapi_14873): the empty patch already passes.

Source: `docs/task_validity.md`, `task_lists/not_gradeable.txt`.

### [fact] Most statements are pull-request titles; about 10 give a runnable example

The agent usually has to work from a title, which limits what any reproduction step can do.

- 55 statements are a title or a link only. 17 contain a code block; 11 have a runnable Python example (10 in valid 112), 5 more a snippet.
- By rules: 101 tasks are solvable from the statement, 11 need names or exact strings the statement never gives (never solved in 31 full runs), 3 pass for free, 14 cannot be graded.
- A model judge scored whether the tests are passable from the statement (0-3). On valid 112: score 0, none of 29 tasks was ever solved; score 3, 23 of 29 were.

Source: Task tab of this page, `scripts/eval/task_nature.py`, `scripts/eval/judge.py`, `task_lists/task_nature.csv`.

### [fact] The size of the gold patch decides: one changed function is solvable, two or more almost never

E4B resolves 15-18 of the 64 single-function tasks per run and 0-1 of the 48 tasks whose fix spans two or more functions.

- Over 32 runs only 6 of those 48 multi-function tasks were ever solved.
- An "other places to change" finder (same line elsewhere, same-name definitions, callers) listed all missed gold functions in 1 of 28 tasks, so it was dropped.

Source: `scripts/eval/patch_targets.py`, Task tab of this page.

### [fact] About 34 tasks are within reach; a run solves about half of them

The loss between "ever solved" and "solved this run" is run-to-run randomness on mid-probability tasks, which is what a second attempt recovers.

- Over 19 runs the model solved about 34 different valid tasks, 15-16 per single-attempt run. 24 tasks were solved by at least one of 7 recent runs (bench24).
- Best of three runs chosen by an oracle gives 20.7; a location vote of three runs adds only 1.
- Five of the 24 are solved about once in 7 runs, so about 19 is the practical ceiling on bench24.

Source: `results/bench24/`, Tasks x runs tab.

### [fact] rich_3468 can pass with a broken patch

Its hidden test returns early, and passes, when `python -m rich` exits with an error, so a patch that breaks the package counts as resolved.

- One of v18 r2's solves is this false positive. Check patches for this task by hand when a count matters.

Source: `results/v18_e4b_fixed129_r2`, verified 2026-11-24.

### [fact] The two-attempt gain is almost all on fastapi

Per repository the mean resolved per run is: single attempt 5.9 fastapi / 6.4 rich / 3.7 requests; picker builds 8.7 / 6.7 / 4.0; self-submit builds 8.3 / 6.5 / 3.7.

- How much of a fastapi-specific gain carries over to the hidden repositories is unknown.

Source: this page, Run detail grouped by repository.

## Harness facts

Verified behaviour of the official harness (swegemma 0.2.11, adk-submission 0.2.13, google-adk 1.36.1) that a design has to work around. A submission cannot change any of it.

### [fact] Keeping thoughts in the history is what overflowed the context

With `include_thoughts: true` the Gemma 4 chat template replays every thought after the last user turn; `include_thoughts: false` strips them while thinking stays on.

- Context-overflow tasks on all 129 (E4B): igor_v2 with thoughts kept 15, v5 11, v6 8. None of them resolved.
- With thoughts stripped the model writes no visible text and keeps no reasoning between steps: only tool calls and their results remain.
- Asking for a visible "NOTE" line before each call made the model reply with text only, which ends turns: E2B scored 0 of 47. Do not ask for visible notes.

Source: `submissions/v3_e4b/configs/`, runs `v3note_*`.

### [fact] The thinking budget is enforced, and it is one fixed number per agent

`thinking_budget` is sent to vLLM as a token budget; a logits processor ends thinking at the limit and the tool call still follows.

- Budget 0 turns thinking off. There is no per-step control: the template reads only on or off, and submissions have no callbacks.
- Budget 1024 cut thinking mid-way and produced repeats about every 13 s; 2048 halved repeats and overflows; 4096 gave no further gain.

Source: `docs/v16_plan.md`, runs `v16_a1b*`, `v16_a4t4096*`.

### [fact] The real prompt limit is 32,768 minus max_output_tokens, and overflow ends the task

vLLM rejects a request when prompt plus `max_output_tokens` exceeds 32,768; the task then ends with an error.

- Submissions cannot manage context: no callbacks are registered and compaction is set only by the runner.
- Compaction fires only when the runner sets it: on Kaggle at 14,336 tokens, locally only with `results/full_run_kc.sh`.
- vLLM's own prefix cache works (about 94% hits); the harness's context cache setting applies only to Gemini.

Source: `harness_reference/`, `logs/vllm_e4b.log`.

### [fact] When a session ends without a submit, the working tree is still graded, except after a crash

At a time limit, tool-budget end or three unanswered nudges, the harness takes the diff of `/workspace` as the patch. After an exception (context overflow inside a parallel agent) it usually captures nothing.

- In v10, 14 of 16 resolved tasks ended "stopped" without a real submit.
- Tasks that end at the time limit: 21-35 per single-attempt run, 15-24 of them with a patch, none resolved. Time is lost only where the edit was wrong anyway.
- The session ends at the first text reply after any agent called `submit_patch`.
- Three consecutive text-only replies end the task; a rerun of the setup script resets that counter, which once produced long restart loops.

Source: `docs/agent_flow.html`, `harness_reference/` (agent_runner.py).

### [fact] Skill scripts cost a tool call and run from a temporary folder

A `run_skill_script` call counts against the tool budget and is refused once the budget is used up.

- The skill folder name must equal the `name:` in its SKILL.md or the submission fails to compile.
- The script is unpacked into a temporary folder and run from there: it must change to the workspace itself and only sees its own skill's files.
- Skill names are not put in the prompt by the harness; the model learns them only from the agent's prompt.
- Gemma writes argument keys alphabetically, and `skill_name` often gets lost after long arguments: E2B had 49 of 70 edit-skill calls rejected. Skills that need code in their arguments are unreliable; use them for fixed scripts with no or short arguments.

Source: `harness_reference/` (skill_toolset.py), runs `v6_*`.

### [fact] What multi-agent structures can and cannot do

Sequential, parallel and loop agents and sub-agents as tools all work; none can be ended or steered by a tool.

- No exit tool exists, so a LoopAgent ends only at its iteration limit or through a submit plus text reply. No callbacks, and no way to force a tool call.
- A nudge restarts the whole pipeline from its first agent; the harness has no resume.
- `include_contents: none` still passes the issue and the current turn's events to the agent.
- Inside a ParallelAgent nothing nudges: a text reply ends that branch.
- A sub-agent used as a tool gets a fresh session, shares the budget, and returns only its last text.
- `output_key` and `{name?}` placeholders pass short text between agents.

Source: `docs/harness_map.html`, `docs/agent_flow.html`.

### [fact] Tool calls are run one at a time across the whole eval process

Synchronous tools run in the event loop, so one attempt's 100-150 s test run freezes the other attempt and the other tasks of that group; model calls still overlap.

- This is why slow test suites (requests, httpx) hurt the two-attempt design: tool wall time per requests task rose from about 200 s to 750-860 s.
- Parallel tool calls in one response are supported end to end, but the model never sends more than one.

Source: `harness_reference/`, v24 full runs.

### [fact] The grader runs only the hidden test files, in a different import mode than the agent's container

A check the agent runs can test the wrong copy of the package unless it runs pytest exactly as the grader does.

- The sandbox holds a released copy of the repository under test in site-packages. The agent container's pytest uses importlib mode, which loads that copy; the grader rewrites the setting to prepend mode, which loads the workspace.
- The grader needs exit code 0 on the test-patch files only. 97 of 129 hidden test files already exist in the snapshot; 85 tasks add tests to existing files.
- Edits to tests, configuration and `pyproject.toml` are stripped from the patch.
- Grading takes about 9-10 s per task.

Source: `docs/sandbox_env_and_verify_import.md`.

### [fact] Stock tools that are not worth using

Graph tools, `write_file`, `read_file` without ranges and `get_status` cost more than they give.

- Graph and embedding tools: data exists for 34 of 129 tasks, similarity search returns unrelated test functions at score about 1.0, neighbours come back empty.
- `write_file`: the model overwrote source files with fragments (v9, v13 explorer). Removed everywhere.
- `read_file`: no line numbers, so the model guesses ranges; in v6, 402 of 736 reads repeated lines already read, and reads were about three times all other tool output together.
- `get_status` reports calls and time left but no token counts.

Source: runs `igor_v2_*`, `v6_*`, `v9_*`; `docs/v16_plan.md`.

### [fact] Local eval mechanics worth knowing

Small things that have each cost a run.

- No resume: rerun the remaining task ids into another folder and merge.
- The public CLI never reads `eval_config.yaml`; `eval.sh` passes the submission's limits as flags.
- Unpacked wheels are cached by name in `$TMPDIR/swegemma_sp_cache_v8`: give a run with a different wheels folder its own `TMPDIR`.
- The harness's `tool_calls` count leaves out submits, sub-agent calls, refused and rejected calls; `scripts/eval/atif_events.py` reads traces correctly.
- Turning on the sandbox's slow dependency path changes nothing (gold still 52 of 129).

Source: `README.md`, `scripts/eval/atif_events.py`.

## How E4B behaves

Measured habits of the model. Designs that fight them lose; designs that use them hold.

### [rule] Put the next step in the last line of the latest tool result

E4B follows the closing line of its newest tool output far more than anything in the prompt.

- "Your first call: run the issue's example" in the prompt: 0 of 11 tasks. The same sentence as the last line of the setup output: 5-7 of 11, and none of 113 tasks without an example invented a script.
- The line must name a real call: "next: review, then submit_patch" made it send `review` as a tool (unparseable in 9% of decisions); "next: run_command with command review" 3%.
- A prompt rule alone gets a restart reply in 6%; the rule plus a helper that refuses to run gets 72%.
- Limit: when the prompt's own numbered steps say "then call submit_patch", changing the last line did not stop early submits (v24m6).

Source: `scripts/eval/replay.py`, `scripts/v19/replay_*.py` (2026-11-24/25).

### [rule] Never show tool-call syntax or copyable example names in a prompt

E4B copies examples literally into real calls.

- v7's prompt showed `edit_file(filepath="...", old_string="...")`: 69 edit calls were rejected because the model sent that keyword syntax as arguments.
- v8's example names (`tests/test_mod.py`, `pkg.mod`) were copied into real commands in 9 of 10 tasks; 179 of 246 pytest commands ran a test file that does not exist.
- A reviewer told to answer "SUBMITTED or NOT SUBMITTED" copied that phrase 53 times.
- Describe arguments in words. Where a template is needed, use upper-case words that a checker can flag if copied.

Source: `scripts/phase_stats.py`, runs `v7_*`, `v8_*`, `v9_*`.

### [rule] Make gates mechanical; E4B does not follow multi-step protocols or obey verdicts

A script that refuses or acts works; an instruction to refuse, wait or re-plan does not.

- v8: the todo list was written in 1 of 10 tasks; the reviewer was told to refuse while it was missing and passed anyway.
- v10: the reviewer passed a failing check 40 times and "submitted" as text without the call in 94 tasks.
- v13: the executor claimed PASS on a failing check.
- A prompt fallback such as "if a command is not found, run setup" never fired; a second agent that simply runs setup again did.
- A stubborn attempt cannot be ended by wording: after "commands are switched off" it replies DONE in 16-42% per refusal and otherwise keeps calling.

Source: `scripts/phase_stats.py`, `scripts/v24/replay_refusal.py`.

### [fact] Past about 10k prompt tokens, half of E4B's calls repeat an earlier call

The exact-repeat rate rises with prompt length: 2% under 5k tokens, 21% at 5-10k, 45% at 10-15k, about 52% above 15k.

- Re-sent failed edits rise from 4% to 58% over the same range. The same shape appears in every setup measured; E2B is worse (25% repeats at 5-10k against 9% for E4B with the same agent).
- A call costs a fixed 3.5k tokens (system prompt, issue, tool schemas) plus about 415 per step; the median task peaks at 10.6k.
- Not proven causal: stuck tasks get long, and loops lengthen prompts. The causal test (pad a trace with irrelevant history) is not done.

Source: `docs/context_length_findings.md`, `scripts/eval/context_repeats.py`.

### [fact] Why edit_file fails: the model re-sends text from before its own change

About 40% of attempts have a failed edit and 20% a streak of three or more; the main cause is a stale `old_string`.

- Causes over 1,032 attempts: lines the attempt's own earlier edit removed 35%, text matching several places 18%, spacing or line joins differ from the view 26%, lines never shown 10%, wrong path 5%, missing argument 5%.
- In v18 r2, 509 of 722 edit calls failed and 356 were re-sends.
- After a failed edit in its real long history the next call is another failing edit in 59% and a matching one in 4%. In a fresh history with one clean view, 88% of its edits match.
- An attempt looping on failed edits calls no helper, so neither a time rule nor a refusal reaches it; the loop runs to the session limit.

Source: `docs/edit_exploration.md`, `scripts/v24/replay_editloop.py`.

### [fact] E4B needs the structured edit tool; it cannot edit through shell text

Without `edit_file`, 28-35 tasks per run never edit at all.

- Heredoc and `sed` edits come out empty, with quoted `\n`, or call tools that do not exist.
- Views with line numbers raise distinct edit failures from 46% to 61%, because the numbers end up in the text to match: `view` prints raw lines.
- Its line-range replacements mostly break the syntax (11 of 20 refused in v24k6).

Source: `docs/edit_plan.md`, runs `v16_a6_*`, `v24k6_*`.

### [fact] The agent works in one pass; after trouble it rarely looks anywhere new

Across 14 single-agent runs, 966 tasks did edit, check, stop; only 295 edited again after a check, and 11 of those resolved.

- After a red check or three failed edits, a file not seen before is opened in 3-9 tasks per run; most only re-view what they saw.
- Of the 45-50 wrong-place tasks per run, about half never get any trouble signal: their last check is green.
- Setups with a reviewer open new files more often after trouble, and those tasks still do not resolve.

Source: `scripts/eval/stages.py`, v16 traces (2026-11-24).

### [fact] A solved task is solved early

Resolved tasks land their first edit 30 to 95 seconds after the agent starts; with no landed edit by 120 seconds a task is almost never resolved.

- 9-16 tasks per run never land an edit.
- In the two-attempt runs the winning attempt's last edit lands at a median of 64 s; 7% after 270 s.
- This is why time limits between 5 and 8 minutes barely change the score.

Source: v18 and v24 traces, `scripts/v24/grace_sim.py`.

### [fact] Text slips are random, not a wording problem

About 12% of attempts on hard tasks end with a text reply that is a command typed as text or a half sentence; replaying those exact decisions gives a proper tool call in 55 of 57 samples.

- Helper commands sent as if they were tools (`view FILE 10 20`) appeared 284 times in 33 tasks of one run.
- Rewording does not remove slips; a second attempt or a nudge absorbs them.

Source: `scripts/eval/replay.py`, v24c traces.

### [fact] Prompt order changes the first call

Moving the issue above the "your first call is always setup" paragraph made the agent skip setup in 4 of 6 tasks; with that paragraph second, setup is first in 129 of 129.

- A prompt rule does not enforce setup either: A4 skipped it in 11-13 tasks per run. A first agent that only runs setup does.
- Replay-test the first call after any prompt reorder.

Source: `docs/v18_plan.md`, `scripts/eval/replay.py`.

### [fact] The model takes agent names and path parts for skill names

Name agents after real skills, and give each agent one skill called `scripts`.

- 9 of 10 "skill not found" errors in v11-v13 used `scripts` (from the path `scripts/x.py`) as the skill name.
- The model also copies its own agent name into `skill_name`.

Source: `docs/v18_plan.md`, runs `sanity*_v13_*`.

### [fact] E4B picks the better of two patches only slightly better than a coin

Shown one good and one bad patch, it chooses the good one in 57-67%.

- Live picker on 35 real mixed pairs: 20 right. Offline with different prompts: 64-70%, and the prompts err on the same pairs.
- No cheap rule does better: smaller patch 59%, finished first 51-62%, fewer calls 66%.
- The one solid rule: when exactly one attempt ended at the time limit, the other one is the good one.

Source: `scripts/v24/grade_pairs.py`, `scripts/v24/replay_picker.py`, `results/replay/pairs.json`.

### [fact] E2B is much weaker than E4B

With the same agent E2B resolves about half as much and repeats itself earlier.

- Same builds, fixed env: v4 E2B {run:v4_e2b_fixed129} against E4B {run:v4_e4b_fixed129}; v0 {run:v0_e2b_fixed129} against {run:v0_e4b_fixed129}.
- All work after v6 uses E4B only.

Source: Runs tab.

## Version history

Every build family in order, with live scores. "What it showed" is the lesson that carried forward. Click a score to open that run.

### [fact!] Timeline of builds and their scores

Scores are resolved tasks per complete full run in the fixed environment, for the task set selected at the top.

| Build | Date | Design | Score per run | What it showed |
|---|---|---|---|---|
| igor_v2 | Nov 16 | reference agent from the 31B project, model line changed: one agent, stock and graph tools, thoughts kept, 28 calls | {runs:igor_v2_e4b_fixed129} | thoughts kept in history overflow the context |
| v0 | Nov 16 | starter agent with a code-analyzer sub-agent, 10 calls, 1 minute | {runs:v0_e4b_fixed129} | limits far too tight |
| v3, v4 | Nov 16 | stock tools only, thoughts stripped; v4 adds a verify skill before submit | {runs:v4_e4b_fixed129} | stripping thoughts is the first real gain; v4's score was not beaten until v13 |
| v5, v6 | Nov 17 | shorter prompt with call deadlines; v6 replaces edit_file with an edit skill | stock env only | skills with code in arguments are unreliable; a .pyc invalidated the v6 run |
| v7 | Nov 17 | batching and lean-context rules, 100 calls | {runs:v7_e4b_fixed129} | the model copied the prompt's call syntax |
| v8 | Nov 17 | plan, todo list, reviewer sub-agent, re-plan on failure | {runs:v8_e4b_fixed129} | E4B ignores the protocol |
| v9, v10 | Nov 18 | reviewer named submit_patch; waste fixes | {runs:v9_e4b_fixed129} ; {runs:v10_e4b_fixed129} | the reviewer echoes the coder's check; same score |
| v11 | Nov 18 | v10 plus a ranked file finder | {runs:v11_e4b_fixed129} | better file ranking does not raise the score |
| v12 | Nov 19 | pipeline planner, todo writer, coder; check script replicates the grader | {runs:v12_e4b_fixed129} | the pipeline runs cleanly and scores the same |
| v13 | Nov 20 | explorer, planner, executor loop, submitter | {runs:v13_e4b_fixed129} | 57 context overflows; a loop needs a signal it does not have |
| v14 | Nov 20 | parallel explorers, planner writes a reproduction script, executor loop | {runs:v14_e4b_fixed129} | 6 of 96 agent-written reproductions are valid |
| v15 | Nov 22 | v14 plus call tracing of the reproduction and a "trusted reproduction" gate | {runs:v15_e4b_fixed129} | best pipeline, but its two runs differ by 5: the noise floor |
| v17 | Nov 22 | v15 with thinking off | {runs:v17_e4b_fixed129} | edits get worse, overflows do not drop |
| v16 A0 | Nov 22 | restart from the design guide: one agent, stock tools, short prompt | {runs:v16_a0_e4b_fixed129} | the same build scored 10 and 16 |
| v16 A1b | Nov 22 | plus `search` and `view` helper commands, stock edit_file | {runs:v16_a1b_e4b_fixed129} ; {runs:v16_a1bt2048_e4b_fixed129} | thinking 2048 halves repeats |
| v16 A2b | Nov 22 | plus `tests` and `review` helpers | {runs:v16_a2bt2048_e4b_fixed129} | plateau |
| v16 A3b | Nov 22 | plus a time line with the next step after every result, repeat notices | {runs:v16_a3bt2048_e4b_fixed129} | plateau |
| v16 A4 | Nov 22 | A3b with raw-line views | {runs:v16_a4_e4b_fixed129} ; thinking 4096 {runs:v16_a4t4096_e4b_fixed129} | best single agent; the base of everything later |
| v16 A5, A6 | Nov 23 | honest test verdicts; A6 removes edit_file for a line-range command | {runs:v16_a5_e4b_fixed129} ; {runs:v16_a6_e4b_fixed129} | no trustworthy signal; E4B needs edit_file |
| v18 | Nov 24 | first agent only runs setup and the test suite, then the A4 coder | {runs:v18_e4b_fixed129} ; variant {runs:v18_a2_e4b_fixed129} | setup is now always first; same score |
| v19 | Nov 24 | runs the statement's example when there is one (prompted from the setup output) | {runs:v19c_e4b_fixed129} | the example is run, the score does not move |
| v20-v23 | Nov 25 | clean-history restart when an attempt is stuck | {runs:v23_e4b_fixed129} | stuck tasks are beyond the model; restarting gains nothing |
| v24c | Nov 25 | two parallel attempts in own copies, then a picker | {runs:v24c_e4b_fixed129} | first design above the plateau |
| v24d | Nov 25 | plus follow-on agents after a text slip | {runs:v24d_e4b_fixed129} | no gain, longer sessions |
| v24e | Nov 25 | plus 90 s grace once one attempt finished, cap on helper calls | {runs:v24e_e4b_fixed129} | same score, shorter |
| v25 | Nov 25 | three attempts with a majority rule | {runs:v25_e4b_fixed129} | no gain, clearly slower |
| v24f | Nov 25 | plus slow tests skipped on reruns | {runs:v24f_e4b_fixed129} | no false "new failures" on slow suites |
| v24f6, v24f5 | Nov 26 | 6-minute and 5-minute sessions | {runs:v24f6_e4b_fixed129} ; 5 min {runs:v24f5_e4b_fixed129} | the limit hardly matters between 5 and 8 minutes |
| v24h6, v24i6 | Nov 26 | robustness: byte-exact patch copy, any sandbox mode, tests import the attempt's own copy | {runs:v24h6_e4b_fixed129} ; {runs:v24i6_e4b_fixed129} | no regression; v24i6 is the Kaggle build |
| v24j6, j8, j3 | Nov 27 | attempts submit themselves; 6, 8 and 3-minute sessions | {runs:v24j6_e4b_fixed129} ; 8 min {runs:v24j8_e4b_fixed129} ; 3 min {runs:v24j3_e4b_fixed129} | about one task lower, 22-40% faster |
| v24j6b, v24m6 | Nov 27 | self-submit with a guard against empty and early submits | {runs:v24j6b_e4b_fixed129} ; {runs:v24m6_e4b_fixed129} | same level |
| v24k6 | Nov 27 | line-number replacement offered after failed edits | {runs:v24k6_e4b_fixed129} | not used by the model; dropped |
| v24n6, p6, q6 | Nov 28 | longer file list in search; per-file function list; 50-line views | {runs:v24n6_e4b_fixed129} ; {runs:v24p6_e4b_fixed129} ; {runs:v24q6_e4b_fixed129} | all the same as v24i6 |
| v24r6 | Nov 28 | the four additions of v24n6, p6, q6 and k6 in one build | {runs:v24r6_e4b_fixed129} | no gain; both runs shared their GPU with another eval |
| v26 | Nov 28 | each attempt split in two: a locate agent (shell only, ends with a note FILE, LINES, FIX), then a fix agent with a clean history; 8-minute sessions | {runs:v26_8_e4b_fixed129} | the note is nearly always written, and the fix agent gets stuck on edits just as often; slower; shared its GPUs with v24r6 |
| v27 | Nov 28 | v24i6 with the attempts keeping the default history setting (`fullhistory`), run with Kaggle's compaction switched on | {runs:v27i6kc_e4b_fixed129} ; v24i6 with compaction {runs:v24i6kc_e4b_fixed129} | the compaction crash stays (3 and 1 sessions); a submission cannot remove it |
| v28 | Nov 29 | v24i6 plus a worked example of a whole task in the attempt prompt (`demo`) | no full run; quick benchmark 16 and 15 of 24 (v24i6: 19 and 18) | the longer prompt costs tasks; not taken further |
| v29 | Nov 29 | v24i6 plus two layout fixes: a tests folder inside the package is found (`anytests`), a package under `lib/` is imported from the attempt's own copy (`libpaths`) | {runs:v29i6_e4b_fixed129} | behaves exactly as v24i6 on our repositories; covers layouts we do not have |

Source: `submissions/`, plans in `docs/v15_plan.md`, `docs/v16_plan.md`, `docs/v18_plan.md`; v24 builds are generated by `scripts/v25/build.py`.

### [fact!] v26 to v29: four follow-ups to v24i6, none of which changes the score

Each of the four is v24i6 (two parallel attempts, then a picker) with one build option added, and each scores the same as v24i6 or lower. v24i6 stays the reference build; only v29's two fixes are worth carrying into later builds.

| Build | Why it was tried | What changed | Result | Verdict |
|---|---|---|---|---|
| v26 (`v26_8_e4b`) | half of the failures happen before the right spot is edited, and failed edits and repeated calls rise with prompt length | option `split`: each attempt is a locate agent that may only read and ends with a three-line note, then a fix agent that starts with a clean history and that note | {runs:v26_8_e4b_fixed129} against {runs:v24i6_e4b_fixed129} | dead end |
| v27 (`v27i6_e4b`) | Kaggle compacts the context at 14,336 tokens, and with two parallel attempts that can crash the session (3 of 50 tasks with 31B on Kaggle) | option `fullhistory`: the attempts keep the default history setting, which removed the crash in a model-free reproduction | with compaction on: {runs:v27i6kc_e4b_fixed129} against {runs:v24i6kc_e4b_fixed129}; crashed sessions 3 and 1 against 2 and 0 | dead end |
| v28 (`v28i6_e4b`) | SWE-agent reports a gain from showing the model one worked task (16.3 to 18.0 with GPT-4 Turbo) | option `demo`: a made-up issue solved step by step, as prose in the attempt prompt | quick benchmark only: 16 and 15 of 24 against 19 and 18 | dead end |
| v29 (`v29i6_e4b`) | Kaggle scores on other repositories; copies of our tasks with a changed folder layout showed two places where the helper commands assumed our layout | options `anytests` and `libpaths` | {runs:v29i6_e4b_fixed129} against {runs:v24i6_e4b_fixed129}; changed-layout sets 17 and 15 of 24, 12 and 9 of 16 | neutral, kept |

- Reading the run names: `_8` and `6` are the session limit in minutes, `i` is the v24i option set, and `kc` means the run had Kaggle's compaction switched on (`results/full_run_kc.sh`), so it compares with `v24i6kc`, not with `v24i6`.
- v26: the locate agent ends with a proper note in 97-99% of attempts and names a gold file in 62-66%, the same rate at which v24i6 aims an edit at a gold file (67%). The fix agent has a streak of three or more failed edits in 19-21% of attempts against 20% without the split, so a long history is not what causes those streaks. Sessions are longer (32 and 50 of 112 at the 8-minute limit). Both runs shared their GPUs with the v24r6 runs.
- v27: the crash has two causes inside ADK, and `fullhistory` removes only one. For E4B the crash costs less than one task per run; for 31B it cost 3 of 50 tasks on Kaggle. What is left is a single attempt or accepting the loss.
- v28: no full run was made, so it has no row on the Runs tab. The model did not copy the example's names and reached its first edit just as fast; the prompt is simply longer.
- v29: on all 129 local snapshots the suite folder and the import path come out exactly as in v24i6, so its full runs are further samples of v24i6. Packaged as `zips/v29i6_e4b/submission.zip` with the model-free checks done; the no-Docker emulation check is not done, `SMOKE_OK` is not written, and it is not approved for upload.
- Full entries: "A locate agent, then a fix agent with a clean history (v26)", "Fixing the compaction crash from inside the submission" (v27), "A worked example of a whole task in the prompt" (v28), and for v29 "A repository layout we do not have: tests inside the package" and "A second layout we do not have: the package under lib/".

Source: `scripts/v25/build.py` (options `split`, `fullhistory`, `demo`, `anytests`, `libpaths`), `submissions/v26_8_e4b`, `submissions/v27i6_e4b`, `submissions/v28i6_e4b`, `submissions/v29i6_e4b`, `results/bench24/`, 2026-11-28 and 2026-11-29.

### [fact] How the current build is put together (v24i6)

`scripts/v25/build.py v24i6_e4b 2 1 90 skipslow time=6 anysandbox` generates the submission; the folder is not edited by hand.

- Structure: a sequential agent holding a parallel agent (attempt 1, attempt 2) and then a picker.
- Each attempt is the v23 single agent working in its own full copy of the repository (`w1`, `w2`). Helper commands print and accept paths with the copy's prefix. Attempts have no `submit_patch`; they end by replying DONE.
- The helper script keeps the patch of the attempt that is furthest along (changed, tested, reviewed) in the real workspace at all times, so whatever ends the session, a patch is graded. In one run 8 of 24 tasks never reached the picker and all 8 were resolved through this fallback.
- The picker takes the only patch, or the only cleanly finished one, and otherwise chooses between two diffs, then submits.
- Options: `skipslow` (tests slower than 1.5 s are left out of reruns), `time=N` (session minutes; attempts stop 90 s earlier), `anysandbox`, `selfsubmit`, `submitguard`, `cleansubmit`, `linefix`, `searchplus`, `searchfuncs`, `view=N`, and from v26 to v29 `split`, `fullhistory`, `demo`, `anytests`, `libpaths`.
- Model-free check of a build in a container: `scripts/v24/check_build.py`.

Source: `scripts/v24/`, `scripts/v25/`, `submissions/v24i6_e4b`.

## Experiments: checking the fix

Can the agent tell that its fix does not work? Every signal tried, and why none ships.

### [dead end] The existing tests do not tell a good patch from a bad one

The `tests` helper says PASS on 64% of unresolved patches, and its "new failures" warning fires as often on good patches as on bad ones.

- New failures: 16% of unresolved, 22% of resolved, 14% of gold patches (a flaky test and intended behaviour changes).
- The related tests do run the changed lines in 72 of 101 failures: they are insensitive, not blind, so coverage does not help.
- Honest wording of the verdicts (A5) changed nothing; the helper was used in only 6-13 tasks.
- Slow suites made it worse until v24f: a timeout kill made other tests fail and they were reported as broken by the change on unchanged code.

Source: `docs/signal_exploration.md`, `scripts/task_validity/signal_bench/`, `results/signal_bench/`.

### [dead end] Tests and reproductions written by the agent are almost never valid

Only 6 of 96 (v14), 11 of 123 (v15) and 9 of 112 (v13) agent-written checks fail on the original code and pass on the gold patch.

- Most reach the changed code (55 of 96) and assert the wrong thing.
- Valid ones sit where the statement already has a runnable example, and never where the hidden test needs a new name.
- A valid test adds no solves: on the 17 tasks that had one, runs without any agent test resolve as many.
- The user's decision (2026-11-24): no agent-written reproduction; reproduce only when the statement gives an example.

Source: `scripts/task_validity/repro_probe/`, `results/repro_probe/`.

### [dead end] A "trusted reproduction" gate adds no precision

v15's rule (the reproduction fails, reaches the planned code, uses no mocks) trusted 17 reproductions of which 5 were valid.

- Verified PASS: 4 of 15 resolved. Unverified PASS: 15 of 58. Pooled over three runs the gate gave no verdict in 273 of 387 task-runs.
- Probe scripts written for the purpose (P1) were sensitive to the gold patch in 26%, the same as v15; a gate on them flagged 43% of unresolved and 33% of resolved patches.
- Only variety helped: two different probes reached 38%.

Source: `docs/v15_plan.md`, `docs/signal_plan.md`, run `v16_p1_e4b_fixed129`.

### [dead end] A reviewer sub-agent repeats the coder's check

In v10 the reviewer's verdict equalled the coder's last check in 164 of 207 reviews and cost 22% of the time.

- When they differed it passed a failing check 40 times and failed a passing one 3 times.
- v8: 14 of 18 PASS verdicts were false.
- The user dropped the reviewer in v12.

Source: `scripts/phase_stats.py`, runs `v8_*` to `v10_*`.

### [dead end] A check keyed on the edited file confirms the agent's own choice

v10's check picked tests by the edited file's name; when nothing matched it ran 0 tests and still printed PASS.

- Even given the gold files, that rule finds the hidden test file in only 63 of 97 tasks.
- The v12 check replicated the grader exactly (same patch extraction, same pytest mode) and agreed with it, but had no test worth running.

Source: `scripts/task_validity/probe_check.py`, analysis of fastapi_9753 (2026-11-19).

### [neutral] Running the statement's example: reliable to trigger, no gain in score

With one line at the end of the setup output, the agent runs the given example as its first call in 5 of 11 tasks; the score stays the same.

- Only 10 valid tasks have a runnable example; 4 of them are never solved and 3 nearly always, so at most 2 can change.
- Of 11 examples only 3 fail on the unchanged code for a repository reason (FastAPI app definitions print nothing without a request).
- Whether a setup runs the example depends on a mandatory step with a fixed file and command, not on a sentence: pipelines with such a step ran it in 8-10 of 10 tasks, one conditional sentence in 0-4.
- When the example was red before and no longer red after the last edit: 3 of 4 resolved; still red: 0 of 3. That before/after use almost never happens.

Source: `scripts/eval/repro.py`, Validation tab, run `v19_e4b_smoke`.

### [fact] Patches break other code and the agent does not notice

Run against the whole existing test suite, 28-43% of patches break tests that pass with the gold patch, and a quarter to a third of those make the package unimportable.

- The grader almost never sees it, because it runs only the hidden test files.
- This matters if the hidden test's files exercise more of the package than ours do.

Source: `scripts/eval/fullsuite/`, `results/fullsuite/wide.json`, Validation tab.

## Experiments: finding the place

About half of the failures happen before the right spot is edited. What was tried to move that.

### [fact] Where tasks are lost

Per single-attempt run on 112 tasks: resolved 15.5, right place but wrong fix 40, gold file never shown 26, edits never aimed at the gold spot 21.5, edit did not land 7.5.

- Per attempt in v24i6: a gold file is viewed in 74%, the gold lines in 57%, an edit is aimed at a gold file in 67%, an edit lands near the gold lines in 48%.
- 18% of attempts open the right file and never see the lines to change; 10% see them and land no edit near them.

Source: Failures and Localization tabs, `scripts/v24/funnel.py`.

### [fact] The search command already ranks well

For the agents' own first queries, a gold file is in the top 5 in 74% and in the top 20 in 87%.

- Top 1 / 3 / 5 / 10 / 20: 49 / 65 / 74 / 83 / 87%. The penalty on documentation folders matters (65% in the top 5 without it).
- Queries built from the issue text are worse than the model's own at the top.
- 34% of queries contain a name found nowhere; 46% a name found in more than 20 files.

Source: `results/search_eval/`, `results/search_eval4/`, `docs/swe_agent_search_experiments.md`.

### [neutral] Showing more search results raises exposure, not what the agent opens

Listing ranks 6-20 (v24n6) showed a gold file more often (first search 59% to 66%) and nothing downstream moved.

- Gold file viewed 74% to 77%, edit aimed at a gold file 67.5% to 67.5%, landed edit near gold lines 48% to 47%. Scores are in the timeline.
- The agent keeps opening what the detailed top entries show.

Source: `scripts/v25/swe_searchplus.py`, runs `v24n6_*`.

### [neutral] A per-file list of matching functions changes nothing

Adding "more matches in: def X, lines a-b" for up to 8 functions per file (v24p6) left gold lines viewed at 55% and landed edits at 48%.

- Offline it looked promising: the function to change holds a match in 80% of cases and is among the 8 listed in 70%.

Source: `scripts/v25/swe_searchfuncs.py`, `results/search_eval5/`, runs `v24p6_*`.

### [neutral] A smaller view window makes no difference

50-line views (v24q6) score the same as the 100-line default.

- SWE-agent's ablation on GPT-4 found 30 lines and whole-file views both worse than 100.

Source: runs `v24q6_*`.

### [neutral] The four SWE-agent additions together add nothing

One build with the longer file list, the function list, 50-line views and the line-number edit (v24r6) scored 17 and 17 of 112, inside the range of v24i6 (17 to 22) and below its mean. Both runs shared their GPU with another eval, so they are a lower bound, not a clean comparison.

- Per attempt, v24i6 (mean of 4 runs) against v24r6 (2 runs): first search lists a gold file 58.5% against 67% and 67%; gold file viewed 74% against 76% and 72%; gold lines viewed 57.5% against 56% and 52%; edit aimed at a gold file 67.5% against 71% and 66%; landed edit near the gold lines 48% against 49% and 43%.
- So the additions stack only at the first step, as each did alone: the gold file is listed more often (in 13-14% of attempts only in the extra file line) and nothing after that moves.
- Search output grew from about 1,500 to 2,300 characters per call.
- The line-number edit was offered in 101 and 94 of 224 attempts, used in 11 and 4, applied in 2 and 2, and no resolved task used it. Same as in v24k6.
- The shared GPU: the v26_8 runs started 9 minutes later on the same two cards. Model calls per minute fell about 10% on the faster card (r1) and about 25% on the slower one (r2); r2 had 52 time limits and 10 empty patches of 112, against 32 and 39 time limits and 6 and 5 empty patches for v24i6 on that card.
- r1 was close to normal speed and still scored 17, so a clean rerun is unlikely to change the picture.

Source: `submissions/v24r6_e4b` (build options `searchplus searchfuncs view=50 linefix`), container check `results/v24r_check/`, runs `v24r6_*`, `scripts/v24/funnel.py`.

### [dead end] Ranking files from the issue text, graph tools and an "other places" finder

None beats the model's own search words.

- A ranked finder over issue names (v11) put the gold file first in 58 of 128 offline and the run scored lower.
- Statement-based ranking: gold file first in 23-35 of 108 against 36-41 for the model's first search.
- Graph and embedding tools: see Harness facts.
- A check of statement names against the patch flagged 10 of 16 resolved patches.

Source: `submissions/v11_e4b/skills/locate`, `scripts/v19/`.

### [fact] What SWE-agent's design says, and how it carried over

Their gains came from an exact search with a capped file list, a 100-line viewer, a linted line-range edit and collapsing old observations. On E4B the first three were neutral; the fourth cannot be built as they did.

- Their ablations (GPT-4 Turbo, default 18.0%): no search 15.7, 30-line viewer 14.3, whole file 12.7, edit without lint 15.0, full history instead of the last five observations 15.0.
- A submission cannot rewrite history. The workable form is a phase split: a locate agent ends with a short note, a fix agent starts clean with the note and one view. Not built.
- All of the first three in one build (v24r6) were neutral as well.

Source: `docs/swe_agent_search_experiments.md`, `docs/swe_agent_design_guide.html`, `results/ext_sweagent_src/`.

## Experiments: editing

Failed edits are the largest execution loss. What was tried.

### [dead end] Replacing edit_file with a line-range edit command

Without the structured tool the model stops editing: A6 scored below A4 and 28-35 tasks never edited.

- Edit loops went down, but 571 edits were undone because the result did not parse.
- Offered only as a fallback after failed edits (v24k6): 87 attempts were offered it, 7 used it, 3 edits applied, no task resolved through it. The replay had predicted 40% uptake.

Source: `docs/edit_plan.md`, `docs/edit_exploration.md`, `scripts/v25/swe_linefix.py`.

### [works] Raw-line views and no numbered listing

Printing file lines without numbers (A4) lowered edit failures caused by numbers copied into the text to match.

- Numbered views raised distinct edit failures from 46% to 61%.
- Kept in every later build.

Source: `docs/v16_plan.md`.

### [neutral] Telling the model which lines are its own change

A closing line in `view` ("lines A-B above are your own change, already applied") lowered stale re-edits from 37% to 22% in replay and did not move the score.

- Kept in the builds since v19c; it costs nothing.

Source: `scripts/v19/add_stale_note.py`, `scripts/v19/replay_stale.py`.

### [dead end] Temperature, prompt rules and corrective messages against edit loops

Higher temperature lowers re-sends a little and makes first edits worse; rules and messages barely register.

- Temperature 0.7 against 0.2: same-edit re-sends 27% against 35%, but first edits that match drop from 82% to 67%.
- A prompt rule "after not found, view, then a 1-3 line old_string": view 18% to 28%.
- The message of a failed `edit_file` comes from the harness and cannot be changed.
- Making the file look missing or empty does not end a loop either (35-42 of 48 next calls are still edit_file).

Source: `scripts/eval/replay.py`, `scripts/v24/replay_editloop.py`.

### [works] A first agent that only runs setup

Putting setup into its own one-sentence agent made it the first call in every task; a prompt rule left 11-13 tasks per run without their helper commands.

- A second copy of that agent catches a skipped setup.
- The first agent must have thinking off and a one-sentence prompt, or it starts working on the issue.
- Score unchanged: those tasks were mostly lost anyway.

Source: `docs/v18_plan.md`, runs `v18_e4b_smoke*`.

## Experiments: loops, restarts and attempts

What happens when the agent gets more than one try.

### [dead end] Loops without a trustworthy signal

Executor loops with a check gate (v13-v15) adjusted 30-37 tasks per run and resolved 1-3 of them, while filling the context.

- v13 had 57 context overflows, v15 31, all in the executor, none resolved.
- In single-agent runs, tasks that stopped after a red check resolved more often than tasks that kept editing: the red was often a false alarm.

Source: `docs/v15_plan.md`, runs `v13_*` to `v15_*`.

### [dead end] Restarting a stuck attempt with a clean history

The restart works mechanically and resolves nothing: v23 asked for a restart in 26 tasks and 2 resolved.

- On 27 stuck-prone tasks: restart asked in 9, an edit landed afterwards in 7, resolved 0.
- A note carried across the restart made the model write the note and keep going: dropped.
- Follow-on agents after a text slip in a two-attempt build (v24d): 1 of 19 solved tasks used one, and half of their calls were refused.

Source: `submissions/v20_e4b` to `v23_e4b`, runs `v20_e4b_smoke*`, `v23_*`, `v24d_*`.

### [works] Two parallel attempts in separate copies

Two attempts raise the mean from 16.1 to about 19 of 112, at the same per-task time when the session is limited to 6 minutes.

- Nine 8-minute runs: mean 19.1 against seven single-attempt baselines at 16.1. Ten 6-minute picker runs: mean 19.5.
- The gain is rescue: one attempt derails (edit loop, text slip, no patch) and the other still finishes. The picker itself is a coin flip.
- The server keeps its speed: 83 tokens/s per stream at 4 streams, 76 at 12.
- The slower GPU brings more sessions to the time limit, but its effect on the score is inside the noise: picker builds averaged 18.6 on the faster card and 20.4 on the slower one, self-submit builds 20.3 and 17.3.

Source: `scripts/v24/`, `scripts/v25/build.py`, Runs tab.

### [fact] Two attempts of different designs solve no more together than two of the same design

Making the two attempts differ would not raise what they solve between them: in full single-attempt runs, a second run adds about 5 tasks to the first whether it is the same design or another one. The two-attempt build already collects most of that.

- Valid 112, full single-attempt runs with at least 13 solved: pairs of the same design (3 pairs) average 16.0 alone and 21.3 together; pairs of different designs (297 pairs, v15 to v23) average 15.4 alone and 20.4 together.
- The two-attempt picker build averages 19.5, so the union of two attempts (about 21) leaves room for about 1.5 tasks, and only through a better choice between the two patches (see "Better pickers").

Source: Tasks x runs tab, computed 2026-11-29 from the `*_fixed129*` result folders.

### [dead end] A third attempt

Three attempts with a majority rule scored the same as two and took 414 s per task against 359 s.

- 53 sessions ran to the limit and 57 tasks never reached the picker.

Source: run `v25_e4b_fixed129_r2`.

### [neutral] The session limit between 5 and 8 minutes

On the faster GPU the score is the same at 5, 6 and 8 minutes; on the slower one 5 minutes costs about a task.

- 6 minutes brings the task time back to single-attempt level (254-262 s against 307-312 s at 8 minutes).
- With self-submit even 3 minutes holds 17.3 on average at 130 s per task.

Source: runs `v24f*`, `v24j3_*`.

### [neutral] Letting attempts submit themselves: one task lower, a third faster

When the first attempt to finish ends the task, sessions are 22-40% shorter and there were no crashed sessions in 5 runs; the mean is about one task lower.

- Picker family mean 19.5 over 10 runs, self-submit family 18.5 over 10 runs.
- The loss: about 6.6 tasks per run submit early, without a clean review, and cut the other attempt off; 11% of those resolve against 20% after a clean review.
- Guards against empty and early submits (v24j6b, v24m6) did not change the level: the prompt's own step "then call submit_patch" drives it.
- Use it when runtime matters, for example with a slower model.

Source: runs `v24j*`, `v24m6_*`.

### [dead end] Better pickers

Nothing tried beats the coin flip by enough to matter.

- Perfect picking would add about 2 tasks per run.
- Running a model-written script under both patches and showing the outputs: outputs differ in 12 of 41 pairs; worth at most half a task per run.
- Letting the later attempt compare its patch with the other's: it never uses the command (right in 38% at best).
- Rewording the picker prompt: the same 64-65% in replay.
- Voting with extra attempts: an estimated 0.3 to 0.6 tasks per run.

Source: `scripts/v24/compare_study.sh`, `scripts/v24/replay_crosscheck.py`, `scripts/v24/pair_features.py`.

### [works] Robustness fixes found by stress tests

Each of these lost real tasks before it was fixed.

- Patch copy byte for byte: files with CRLF line ends, non-UTF-8 bytes or non-ASCII names were lost when moved as patch text (v24g).
- Git index copied with its timestamps: a same-size edit in the same clock tick looked unchanged and the attempt's own change was undone (3 of 60 in a container test).
- Tests import the attempt's own copy: for `src/` layouts the tests ran whatever patch the main workspace held (v24i).
- Slow tests skipped on reruns and failures after a timeout kill no longer reported as new (v24f).
- A cap on all helper calls per attempt, so the picker keeps some of the 100-call budget.

Source: `scripts/v25/`, `results/v24f_stress`, `results/v24g_stress`.

### [fact] Context overflow inside a parallel attempt is a local effect only

Without compaction, 0-3 sessions per picker-build run end with "unhandled errors in a TaskGroup" when one attempt loops on failed edits until its prompt exceeds the window. On Kaggle the context is compacted long before that, so this error does not occur there.

- 7 such sessions in 10 local runs of v24f6, v24h6 and v24i6; 4 of them still had a patch graded, none resolved.
- Self-submit builds avoid most of it (0 crashes in 5 runs).
- With Kaggle's compaction turned on locally there is no overflow at all; the crash that exists there is the compaction one (see "Fixing the compaction crash from inside the submission").

Source: runs `v24i6_*`, `v24i6kc_*`.

## Experiments: thinking, prompt and context

### [works] Thinking on, budget 2048, thoughts stripped from history

This is the setting of every build since A1b.

- Thinking off (v17): edit failures 81% against 63%, empty patches 42 against 16, and overflows did not drop because the reasoning moved into visible text.
- Budget 1024 cuts thoughts and causes repeats; 4096 with a larger output limit scored the same.

Source: runs `v17_*`, `v16_a1b*`, `v16_a4t4096_*`.

### [neutral] Shorter prompts and fewer stages

Prompt length between about 320 and 1,200 words made no measurable difference in score.

- The numbered-stage prompt is not what makes the agent linear: every setup from v0 on behaves the same way after its first landed edit.

Source: `docs/v18_plan.md`, runs `v18_a2_*`.

### [dead end] A locate agent, then a fix agent with a clean history (v26)

The split works mechanically and changes neither step: {runs:v26_8_e4b_fixed129} against {runs:v24i6_e4b_fixed129} for the same design without it.

- Build: `scripts/v25/build.py v26_8_e4b 2 1 90 skipslow time=8 anysandbox split`. Each attempt is `locate_N` (shell only; ends with three lines FILE, LINES, FIX) and then `attempt_N`, which starts with a clean history, that note and setup's summary of what was viewed.
- Smoke test on 6 usually solved tasks: 6 of 6, every note precise, no failed edit in 12 fix agents. The full runs did not hold that up.
- Per attempt on valid tasks (two full runs): the locate agent ends with a proper note in 97-99%; the note names a gold file in 62-66% (without the split an edit is aimed at a gold file in 67%); its lines are near the gold lines in 41-43%; the fix agent lands an edit in 91-92%, has a failed edit in 32-33% (40% without the split) and a streak of three or more failed edits in 19-21% (20% without).
- So the streaks of failed edits are not caused by a long history: a fix agent with a short one gets stuck exactly as often. They come from re-sending text from before its own change and from inexact or ambiguous `old_string`s.
- The split costs time: mean task 314 s and 395 s, 32 and 50 sessions at the 8-minute limit.
- Still not run: the causal test of the context-length correlation (padding real trace prefixes with irrelevant history and measuring repeats of the next action, E4B against E2B).

Source: `docs/swe_agent_search_experiments.md` section 8.3, `docs/context_length_findings.md`, `scripts/v25/locate.md`.

### [dead end] A worked example of a whole task in the prompt

SWE-agent's demonstration, as twelve lines of prose in the attempt prompt, lowers the score on the quick benchmark: 16 and 15 of 24 against 19 and 18 for the same build without it.

- Build: `scripts/v25/build.py v28i6_e4b 2 1 90 skipslow time=6 anysandbox demo` (text in `scripts/v25/demo.md`): one made-up issue, then search, view, edit, tests, review, DONE, with names that exist in none of our repositories.
- bench24, two replicates each, run alternately on 2026-11-29: v28i6 16 and 15, v24i6 19 and 18. Lost with the example in both replicates: fastapi_14463 and requests_6644.
- The model did not copy the example's names (0 occurrences in its commands) and reached its first edit just as fast (median 4 calls before it), so the loss is not a copying effect; the prompt is simply longer.
- Not taken to full runs. Their gain (16.3 to 18.0 on GPT-4 Turbo) came with a model that needed to learn the interface; here the helper outputs already name the next step.

Source: `results/bench24/v28i6_e4b_*`, `results/bench24/v24i6_e4b_k*`.

## Evaluation method

How results are measured and compared, and the tools built for it.

### [rule] Quote numbers only from this page, with denominator, environment and status

Regenerate the page first (`python3 scripts/eval/run_summary.py`) and say which task set was selected.

- Ad-hoc recounts mixed running and finished runs, stock and fixed environments, and different denominators.
- A run marked invalid (the model was never called) is not an agent result; a cell marked E is a harness error before the model ran.
- From the round after 2026-11-16 every run uses all 129 tasks. Never stop a running round to change its scope.

Source: `scripts/eval/README.md`.

### [rule] A single run moves by about 6 tasks; compare by replicates on both GPUs

The same build scored 10 and 16 (A0), 19 and 14 (v15), 17 and 23 (v24f6). Differences under 5 between two single runs mean nothing.

- Standard deviation of a two-attempt build is about 1.4 to 2 tasks; ten runs per family were needed to see a one-task difference.
- The GPUs are not interchangeable: the slower card gives about 12 more time limits per single-attempt run. Run each build once per GPU.
- Compare configurations by fresh replicates. A build's score on tasks that were selected because earlier runs solved them is inflated.

Source: Runs tab.

### [rule] The cheap-to-expensive order for testing an idea

Replay, then a container check, then bench24, then one full run per GPU.

1. **Replay rig** (`scripts/eval/replay.py`): 100 decisions in about 8 minutes, no sandbox. Tests whether a wording or tool output changes the next call. It matched real behaviour on first calls and on behaviour after failed edits, but once predicted 40% uptake of a command that the full run did not show.
2. **Container check** without the model (`scripts/v24/check_build.py`): the build's scripts do what they should in both sandbox modes.
3. **bench24** (`results/bench24.sh <submission> <label>`): 24 solvable tasks on both GPUs, 20 minutes.
4. **Full runs** (`results/full_run.sh <submission> <label> <port>`): 3 hours each, one per GPU.

Do not run replays or Docker-heavy checks against a GPU that is running a timed eval.

Source: `scripts/eval/replay.py`, `results/bench24/`.

### [fact] The four-stage diagnosis on this page

Every run gets the same per-task diagnosis: the task's nature, localization, edit, validation, and the first stage that failed.

- Localization: the level shown to the model and the level its edit attempts aimed at (file, function, lines within 3 of a gold line).
- Edit: the final patch against the gold patch, tests fixed and broken against a base and gold baseline.
- Validation: did it run the statement's example, did it check after its last edit, does its verdict match the grader, did the patch break the whole suite.
- Code: `scripts/eval/metrics.py`, `stages.py`, `task_nature.py`, `repro.py`; cached per run in `results/<run>/eval_metrics.json`. Bump `VERSION` in `metrics.py` when the logic changes.

Source: `scripts/eval/README.md`.

### [fact] Model-free measurement tools

Several questions can be answered without running the agent.

| Tool | What it answers |
|---|---|
| `scripts/task_validity/probe_check.py`, `run_folders.py --mode probe` | grades any patch with the real grader (34 of 34 regraded patches matched the run) |
| `scripts/v24/grade_pairs.sh` | which of two attempts' patches was good |
| `scripts/task_validity/repro_probe/` | is an agent-written test valid (fails on base, passes on gold) |
| `scripts/task_validity/signal_bench/` | how a verdict signal splits resolved from unresolved patches |
| `scripts/eval/fullsuite/run.sh` | does a patch break the existing suite |
| `results/search_eval*/check.py` | where the search command ranks the gold file for real queries |
| `scripts/v24/funnel.py` | search, view, aim, landed-edit funnel per attempt |
| `scripts/eval/context_repeats.py` | repeat rate by prompt length |
| `scripts/phase_stats.py` | calls, time and context by phase; protocol slips |

### [fact] How to run things

The commands used daily.

```
# serve E4B: GPU1 on port 8001, second server on GPU0 port 8003
.venv/bin/python scripts/serve.py e4b --submission submissions/<name>

# full run in the fixed environment (all 129 tasks, about 3 h)
scripts/eval_fixed.sh e4b submissions/<name> results/<name>_fixed129 --concurrency 4
results/full_run.sh <submission> <label> <port>

# build a v24-family submission
python3 scripts/v25/build.py <name> 2 1 90 skipslow time=6 anysandbox

# this page, and the trace viewer its links open
python3 scripts/eval/run_summary.py
scripts/viz.sh
```

Source: `README.md`.

### [rule] Operational pitfalls

Each of these has cost a run.

- Syntax-check skill scripts with `ast.parse` or `PYTHONDONTWRITEBYTECODE=1`, never `py_compile` inside `submissions/`.
- Do not edit a shell script in place while zsh is running it; write a new file and move it.
- Run `scripts/eval/baseline.sh`, the full-suite check and emulations only when no timed eval is running.
- Launchers do not check each other. Before starting a timed run, make sure no other session is about to start one on the same GPU: v24r6 and v26_8 shared both cards for three hours on 2026-11-28 and neither result is clean.
- The `sub12_igor_v2` eval and its containers belong to the other project.
- Asking before pushing Kaggle kernels: they use the weekly GPU quota.

## Open questions and next steps

What is not known yet, in rough order of value.

### [neutral] A repository layout we do not have: tests inside the package

Moving `tests/` inside the package (as in numpy-style repositories) does not break the build: 19 and 15 of 24 on the shifted copies of the quick-benchmark tasks against 19 and 18 in the normal layout, and no task is lost in every replicate. One dependence was found and fixed without a change in score.

- The set: `scripts/layout/make_layout_set.py` writes `local_env/layout/{envs,snapshots}` (bench24 tasks with `tests/` moved to `rich/tests`, `fastapi/tests`, `src/requests/tests`; patches and test patches rewritten). All 24 are gradable there: reference patches pass, empty patches fail. Runner: `results/layout24.sh <submission> <label>` (results in `results/layout/`).
- What depended on the layout: setup's suite step looked only for a top-level `tests`, `test` or `testing` folder, so it told every attempt "this repository has no tests folder" (58 of 58 first setup calls) and gave no list of tests that already fail. The other commands (`search --tests`, `tests`, `review`) work from file names and imports and were unaffected.
- Fix: build option `anytests` (`scripts/v25/setup_anytests.py`, build `v29i6_e4b`): the suite step also finds the tests folder inside the package with the most test files. With it the suite ran in 48 of 48 first setup calls. Score on the shifted set: 17 and 15, the same as without it within the noise of this benchmark. In repositories with a top-level tests folder the build behaves as v24i6.
- The "NEW FAILURES" reports seen in the shifted runs were real failures caused by the attempts' edits (checked on rich_3454, fastapi_14492, requests_7315), not an effect of the layout.
- Four shifted replicates average 16.5 against 18.5 for two normal ones; with about 1.7 tasks of spread per replicate this is not a reliable difference.
- This covers one layout only. Other properties of unfamiliar repositories (other test runners, required pytest plugins, very large repositories) are not covered by any local data.

Source: `results/layout/`, `results/bench24/v24i6_e4b_k*`, 2026-11-29.

### [neutral] A second layout we do not have: the package under lib/

With the package moved under `lib/`, an attempt's test and example runs imported the root tree, not the attempt's own copy. The build option `libpaths` fixes that; the score is the same with and without it: 12 and 9 of 16 against 11 and 12, and 12 and 12 for the same tasks in the normal layout.

- The set: `scripts/layout/make_layout_set.py lib` writes `local_env/layout_lib/` (bench24 tasks with the package under `lib/`). 16 of 24 are usable (`task_lists/layout_lib_ok.txt`): in 7 the empty patch passes as well, and in one (`rich_3468`) the reference patch fails. Runner: `results/layoutlib.sh <submission> <label>`.
- Cause: the sandbox makes every top-level folder of `/workspace` importable; the helper put only the copy's root and `src/` first on the import path. Checked in the sandbox image: with fastapi under `lib/`, the helper's environment imports `/workspace/lib/fastapi`.
- Fix (`scripts/v25/swe_libpaths.py`): the copy's `lib/`, `python/` and similar folders, or a top-level folder with its own `pyproject.toml` or `setup.py`, are added when they hold a package the root and `src/` do not provide; a folder that would hide a standard-library module is left out. On one snapshot each of fastapi, rich, requests and httpx the import path is exactly what it was.
- Build `v29i6_e4b` = v24i6 + `anytests` + `libpaths`. On the normal quick benchmark it scores 18 of 24 (v24i6: 19 and 18).
- Full runs: {runs:v29i6_e4b_fixed129}, no crashed session. On all 129 local snapshots the import path and the suite folder come out exactly as in v24i6, so on our repositories these are further runs of the same behaviour ({runs:v24i6_e4b_fixed129}).
- Packaged as `zips/v29i6_e4b/submission.zip` with the model-free checks done (`zips/v29i6_e4b/CHECKS.txt`); the no-Docker emulation check is not done and `SMOKE_OK` is not written.
- Why a wrong test target costs nothing measurable: the patch is collected from the copy either way, and the test result does not decide much (see "The existing tests do not tell a good patch from a bad one").

Source: `results/layout_lib/`, `results/bench24/v29i6_e4b_1_*`, 2026-11-29.

### [fact] Replacing the project's name everywhere costs about a tenth of the solved tasks, not more

With `rich`, `fastapi` and `requests` renamed throughout (package, imports, class names, tests, docs, statement, patches) the same build solves 15, 16, 16 and 16 of 23 tasks against 19, 18, 17 and 16 under the real names. Knowing the library by name is a small part of the local score at most; it does not explain a public score three times lower than the local one.

- The set: `scripts/layout/make_rename_set.py` writes `local_env/layout_rename/` (`rich` to `glint` including `Rich` and `__rich_console__`, `fastapi`/`FastAPI` to `swiftapi`/`SwiftAPI`, the whole word `requests` to `fetchlib`). 23 of the 24 bench24 tasks are gradable in that form (`task_lists/layout_rename_ok.txt`; `rich_3468` fails with the reference patch). Runner: `results/layoutset.sh layout_rename <submission> <label>`.
- v24i6, four replicates each, run alternately on 2026-11-29: mean 15.8 renamed against 17.5 real, a difference of 1.7 tasks at about 0.7 of standard error.
- By repository (solved task-runs, real against renamed): rich 25 against 20 of 28, fastapi 30 against 29 of 44, requests 15 against 14 of 20. By task: `rich_2725` 4 against 1, `requests_7427` 3 against 0, `rich_4077` 4 against 2, and `requests_7205` 2 against 4 the other way.
- In the lost `rich_2725` runs the attempts edited `box.py` when the fix is in `table.py`; the commands themselves worked.
- What this cannot show: the code is unchanged, so a model that knows these code bases still recognises them. Only tasks from repositories it has never seen can measure that.

Source: `results/layout_rename/`, `results/bench24/v24i6_e4b_k*`.

### [open] An evaluation set from other repositories

The hidden test uses private repositories other than ours, and no local number says how a design transfers. After v24i6 scored 0.06 this is the most valuable missing measurement.

- Candidate: the public Kaggle dataset `ozgung/g4-oodc`: 186 tasks in 148 repositories (built from SWE-rebench), competition task format, offline wheels per repository; 58 tasks in 50 repositories are marked gradable with the gold patch passing on Python 3.13. That is the size of Kaggle's public set.
- State on 2026-11-28 21:00 UTC: partly downloaded to `ood_data/` (index files, 59 snapshots, 162 of 785 wheel files, about 2 GB), then Kaggle rate-limited the account's dataset downloads. The download was started without the user's go-ahead and is stopped until they decide; nothing has been run on it.
- Ready for when it continues: `scripts/ood/fetch_oodc.py` (fetch, resumable), `scripts/ood/build_ood_envs.py` (environment folders under `ood_data/envs` in the layout of `local_env/envs`), and `scripts/local_env/run_folders.py` takes `SWE_ENVS_DIR` and `SWE_SNAPSHOTS_DIR`. Keep its results out of `results/`.
- Plan: gold and empty checks on the 58, then several runs of a single-attempt and a two-attempt build, then read where they fail.

Source: `docs/rl_lora_plan.md`, `ood_data/g4-oodc/README` (the dataset's own description).

### [open] Which build for the final two selections

Not decided. The candidates are the picker build v24i6 (highest local mean; 0.06 on Kaggle), a self-submit build (shorter, no crashes) and the same build with the 31B model at a 5-minute limit (0.10 on Kaggle). Ready zips: `zips/v24i6_e4b`, `zips/v24j6b_e4b`, `zips/v24i5_31b`.

### [open] Ideas not yet tried

- Ranks 6-20 of the search shown with the same detail as the top five.
- A stop for context overflow inside an attempt.

Source: `docs/swe_agent_search_experiments.md` section 9.

## Where things are

### [fact] Documents

| Document | Content |
|---|---|
| [docs/harness_map.html](docs/harness_map.html) | flow charts of the official harness |
| [docs/agent_flow.html](docs/agent_flow.html) | step-through of one task: model calls, budget gate, nudges, exits, grading |
| [docs/swe_agent_design_guide.html](docs/swe_agent_design_guide.html) | the design guide v16 was built from |
| [docs/task_validity.md](docs/task_validity.md) | which tasks can be graded and why |
| [docs/sandbox_env_and_verify_import.md](docs/sandbox_env_and_verify_import.md) | sandbox setup, wheel selection, the import-mode problem, the fixed environment |
| [docs/v15_plan.md](docs/v15_plan.md), [docs/v16_plan.md](docs/v16_plan.md), [docs/v18_plan.md](docs/v18_plan.md) | plans and smoke logs of those builds |
| [docs/signal_plan.md](docs/signal_plan.md), [docs/signal_exploration.md](docs/signal_exploration.md) | the "does my fix work" signal study |
| [docs/edit_plan.md](docs/edit_plan.md), [docs/edit_exploration.md](docs/edit_exploration.md) | failed edits and the line-range edit |
| [docs/context_length_findings.md](docs/context_length_findings.md) | repeats against prompt length |
| [docs/31b_runtime_study.md](docs/31b_runtime_study.md) | 31B against E4B run time, Kaggle kernels |
| [docs/swe_agent_search_experiments.md](docs/swe_agent_search_experiments.md) | SWE-agent's search design and the search experiments |
| [docs/rl_lora_plan.md](docs/rl_lora_plan.md) | fine-tuning plan and competition facts |

### [fact] Code and data

| Path | Content |
|---|---|
| `submissions/` | every build; v24 family folders are generated |
| `scripts/v25/build.py`, `scripts/v24/` | the v24 build and its analysis scripts |
| `scripts/eval/` | this page and the standard diagnosis (see its README) |
| `scripts/v19/`, `scripts/eval/replay.py` | replay drivers |
| `scripts/task_validity/` | gold and empty verification, probes, signal bench |
| `scripts/v31b/` | 31B timing and Kaggle kernels |
| `scripts/eval.sh`, `scripts/eval_fixed.sh`, `scripts/serve.py`, `scripts/viz.sh` | run, serve, view traces |
| `scripts/scheduled_submit.sh`, `scripts/check_hostnb.py` | gated Kaggle upload and the host-notebook replica |
| `results/<run>/` | one folder per run: results, traces, patches, test outputs |
| `results/bench24/`, `results/replay/`, `results/signal_bench/`, `results/search_eval*/`, `results/subproc_emul/`, `results/v31b_timing/` | outputs of the offline studies |
| `task_lists/` | valid 47, valid 112, not gradeable, task nature and judge tables |
| `local_env/` | the corrected dependency folders |
| `zips/` | packaged submissions with their smoke markers |
