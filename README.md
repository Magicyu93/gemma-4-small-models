# A bug-fixing agent with Gemma 4 E4B: experiments from the Kaggle Gemma 4 Developer Agent competition

This repository holds my work on the Kaggle competition
[Gemma 4 Developer Agent](https://www.kaggle.com/competitions/gemma-4-developer-agent), small-model track: about 75
versions of a software-engineering agent for **Gemma 4 E4B** (4-bit), a local evaluation setup that runs the
competition's own harness unmodified, and a detailed record of what helped and what did not.

The agent receives a repository snapshot and an issue, edits the code, and is graded by hidden tests. A submission
is only YAML, prompts and skill scripts; the harness, tools and model server are fixed by the competition.

**In short:** across very different single-attempt designs, E4B averages 12-17 of 112 locally gradeable tasks per
run (two runs of the same build can differ by 5). Only one change moved that: running **two attempts in parallel and picking one patch** (about 19.5 of 112 over 10 runs). On
the competition's hidden tasks, which come from other repositories, the best E4B entry scored 0.08 and the
two-attempt design with the 31B model 0.10. Most of the value here is in the negative results and the tooling.

## Explore the results: the run summary page

**[Open the run summary](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html)**: one self-contained page with all 171 evaluation runs (full, smoke and Kaggle-notebook runs), each scored task by
task, and the project's knowledge base. Every number in this README can be checked there.

[![The Runs view: every full run on the 112 gradeable tasks, sorted by tasks resolved, with where the other tasks failed](docs/img/run_summary_runs.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=runs&set=v112&group=fixed)

It answers three kinds of question:

- **How do the builds compare?** [Runs](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=runs&set=v112&group=fixed) lists every run with tasks
  resolved and the pipeline stage where each failed task stopped. Click a column to sort. The other tabs break that
  down by [task property](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=task&set=v112&group=fixed) (is the issue clearly explained? does it give an
  example?), by stage ([localization](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=loc&set=v112&group=fixed),
  [edit](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=edit&set=v112&group=fixed), [validation](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=val&set=v112&group=fixed)),
  [failure type](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=fail&set=v112&group=fixed) and [time and tool calls](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=budget&set=v112&group=fixed).
- **What did one run do on each task?** [Overview](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=overview&set=v112&run=v24i6_e4b_fixed129_r4&cmp=v16_a4_e4b_fixed129)
  compares two runs, here the final two-attempt agent against the best single agent;
  [Run detail](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=detail&set=v112&run=v24i6_e4b_fixed129_r4) has one filterable row per task.
  [Tasks × runs](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=matrix&set=v112&group=fixed) shows which tasks each run solved, so you can see which
  tasks are easy, which are luck and which no build ever solves.
- **What was learned?** [Knowledge base](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=kb): 97 entries (facts, rules, experiments that worked, had
  no effect or were dead ends), each with its evidence. Scores in the text are counted live from the runs.

| Two runs compared | Tasks × runs | Knowledge base |
|---|---|---|
| [![Overview of the final agent v24i6 against v16_a4](docs/img/run_summary_overview.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=overview&set=v112&run=v24i6_e4b_fixed129_r4&cmp=v16_a4_e4b_fixed129) | [![Tasks x runs matrix](docs/img/run_summary_matrix.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=matrix&set=v112&group=fixed) | [![Knowledge base tab](docs/img/run_summary_kb.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=kb) |

The **Tasks** switch at the top changes which tasks every number counts: valid 112, valid 47 (gradeable in the stock
sandbox), the 50 tasks of the Kaggle-notebook runs, or all 129. Agent traces are not published, so the trace links
of the local page are left out.

## Results

Local numbers are on **valid 112**: the public tasks whose reference patch passes and empty patch fails once test
dependencies are corrected (`task_lists/gradeable_correct_deps.txt`), run in that corrected ("fixed") environment.
Every run with its per-task results is on the [run summary page](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html)
([`results/run_summary.html`](results/run_summary.html) in the repository).

| Build | Design | Local, valid 112 | Kaggle public leaderboard (58 hidden tasks) |
|---|---|---|---|
| igor_v2 (public notebook, baseline) | one agent, stock tools | 11 | 0.12 with 31B |
| v4 | stock tools, thoughts stripped from the history, a verify step | 15 | |
| v13 | explore, plan, executor loop, submit | 17 | 0.08 with E4B |
| v16_a4 | one agent with shell helper commands | 16, 16 | 0.06 with E4B |
| **v24i6** | **two parallel attempts + picker, 6-minute limit** | **20, 19, 17, 22** | 0.06 with E4B |
| v24i5 (31B) | the v24 design with a 5-minute limit | (31B does not fit locally) | 0.10 with 31B |

The public score is solved tasks out of 58 (0.08 = 5, 0.10 = 6, 0.12 = 7). On the host's small-model leaderboard
the top score was 0.12; 0.08 placed about 200th of 1,650 teams.

Private Kaggle notebook runs with the competition's hardware (4x L4) and harness settings, on the same 50 public
tasks: v24i5 with 31B 15/50 and with E4B 7/50; igor_v2 with 31B 15/50.

## The final agent: `submissions/v24i6_e4b`

- **Two attempts at once** (ADK `ParallelAgent`): each attempt is a single agent working in its own full copy of
  the repository (`/workspace/w1`, `/workspace/w2`) and ends by replying DONE.
- **Helper commands** installed by a skill script (`swe.py`): `search`, `view`, `tests`, `review`, `repro`. They keep
  tool output short, because E4B starts repeating itself once its prompt passes about 10k tokens.
- **Safety net:** from minute 4 the furthest attempt's patch is copied into `/workspace`, so the harness's
  fallback diff always has something to grade; attempts stop at 5m45s or 40 commands.
- **Picker:** identical patches or a single finished attempt are taken as they are; otherwise a picker agent sees
  both diffs and chooses (right in 67-70% of disagreements offline), then submits.
- **`anysandbox`:** the scripts work out their paths from the environment, because Kaggle scores in a no-Docker
  sandbox that rewrites `/workspace` only inside shell command lines, not inside scripts.

Diagrams of the harness and of one task's life: [harness map](https://magicyu93.github.io/gemma-4-small-models/docs/harness_map.html),
[agent flow](https://magicyu93.github.io/gemma-4-small-models/docs/agent_flow.html).

## What I learned

The full lab notebook is [`docs/knowledge_base.md`](docs/knowledge_base.md), easier to read as the
[Knowledge base tab](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=kb) of the run summary. The findings most likely to be useful elsewhere:

1. **A plateau across designs.** One agent, planner + executor pipelines, reviewers, todo lists, restarts: all average
   12-17 of 112. Two runs of the same build differ by up to 5 tasks, so compare replicates, not single runs.
2. **Only a second attempt helped** (+3 tasks), mostly by rescuing an attempt that went off track rather than by
   finding better fixes.
3. **There is no reliable "my fix works" signal for a small model.** Agent-written reproduction tests were valid
   in at most 11 tasks per run; existing tests and probe scripts did not separate good patches from bad ones
   ([`docs/signal_exploration.md`](docs/signal_exploration.md)).
4. **Context length drives failures.** Exact repeated calls rise from 2% under 5k prompt tokens to about 50% past
   10k ([`docs/context_length_findings.md`](docs/context_length_findings.md)).
5. **E4B follows the last line of its latest tool result more than the prompt.** Steering text in tool output
   works; rules in the system prompt are often ignored, so gates have to be mechanical.
6. **Search changes were neutral.** SWE-agent-style search, wider views, line-range edits and a locate-then-fix
   split all scored the same within noise
   ([`docs/swe_agent_search_experiments.md`](docs/swe_agent_search_experiments.md)).
7. **The scoring environment differs from the obvious local one.** The no-Docker sandbox rewrites paths only in
   command lines ([`docs/sandbox_env_and_verify_import.md`](docs/sandbox_env_and_verify_import.md)); with the
   shipped dependencies only 47 of the 129 public tasks grade correctly, 112 after corrections
   ([`docs/task_validity.md`](docs/task_validity.md)); Kaggle compacts the history at 14,336 tokens, which turned
   out to cost E4B nothing.
8. **31B on L4 is only 1.2x slower per task than E4B** and solves about twice as many tasks; earlier 31B timeouts
   came from broken helper scripts, not model speed ([`docs/31b_runtime_study.md`](docs/31b_runtime_study.md)).

## Reproduce

Used here: one RTX 5070 Ti (16 GB) and one RTX 4070 SUPER (12 GB); one GPU is enough. Linux, Docker, zsh, an NVIDIA
driver for CUDA 12.8, [uv](https://docs.astral.sh/uv/), and the Kaggle CLI with the competition rules accepted.

```bash
./setup.sh   # competition data, official wheelhouse, .venv, sandbox images, corrected-dependency task folders

# serve E4B on port 8001 (weights download from Hugging Face on first start)
.venv/bin/python scripts/serve.py e4b --gpu 0 > vllm_e4b.log 2>&1 &

# two tasks as a smoke test, then a full fixed-env run (about 3 h at concurrency 4)
scripts/eval_fixed.sh e4b submissions/v24i6_e4b results/smoke_v24i6 --task-ids rich_3905 fastapi_14463
scripts/eval_fixed.sh e4b submissions/v24i6_e4b results/v24i6_e4b_fixed129_mine --concurrency 4

python3 scripts/eval/run_summary.py   # rebuild results/run_summary.html
```

The eval scripts rebuild `results/run_summary.html` from the local `results/` folders when they finish. The
published page has columns computed from traces that are not in this repository, so keep a copy of it first.

More on the local setup (what is official and what is local, phase statistics, the trace viewer):
[`docs/local_eval.md`](docs/local_eval.md). To submit a build to Kaggle, zip the contents of its folder as
`submission.zip`, with every `model:` line set to a competition model name (`gemma-4-e4b-it-qat-w4a16-ct` or
`gemma-4-31b-it-qat-w4a16-ct`) and no `__pycache__` or `.pyc` files inside (the validator rejects them).

## Repository map

| Path | What |
|---|---|
| `submissions/` | every agent version; each `agent.yaml` starts with a comment saying what changed and why |
| `scripts/` | `serve.py`, `eval.sh` (stock env), `eval_fixed.sh` (fixed env), `eval/` (run summary, stage metrics, replay rig), `local_env/` (builds the fixed env), and one folder per study (`v16` ... `v31b`, `task_validity`, `layout`, `ood`) |
| `docs/` | knowledge base, study write-ups, harness diagrams |
| `task_lists/` | task sets: valid 112, valid 47, the 50-task Kaggle-notebook set, and others |
| `results/` | `run_summary.html` ([live](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html)) plus each run's `task_results.jsonl` and `summary.json` (traces are not included) |
| `local_env/` | the dependency corrections for local grading (`extras.json`, extra wheels) |

## A note on the docs

The docs are a working lab notebook, kept with an AI coding assistant; "the user" in them is me. Some refer to
`../gemma-4-developer-agent`, my separate 31B workspace, which is not published.

## Acknowledgments and license

Thanks to the competition hosts for releasing the harness as wheels, and to the author of the public notebook that
the `igor_v2` baseline comes from. This repository's own code is under the MIT license (`LICENSE`); the competition
harness and data and the Gemma models are under their own terms and are not included (`NOTICE.md`).
