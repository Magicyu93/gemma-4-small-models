# A bug-fixing agent with Gemma 4 E4B

My work on the Kaggle competition [Gemma 4 Developer Agent](https://www.kaggle.com/competitions/gemma-4-developer-agent)
(small-model track): about 75 versions of a software-engineering agent for **Gemma 4 E4B**, a local setup that runs
the competition's harness unmodified, and a record of what helped and what did not.

**In short:** single-attempt designs, however they are structured, solve 12-17 of the 112 locally gradeable tasks per
run. Only **two attempts in parallel with one patch picked** did better: about 19.5 per run over 10 runs. On Kaggle's
hidden tasks, which come from other repositories, the best E4B entry scored 0.08, and the two-attempt design with 31B
scored 0.10.

## Browse the results

- **[Run summary](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html)**: all 171 runs,
  scored task by task and by pipeline stage, plus the knowledge base (97 findings, each with its evidence).
- **[Agent traces](https://magicyu93.github.io/gemma-4-small-models/trace_viewer/)**: every model call and tool
  call of 10 key runs, replayed in my [LLM Visualizer](https://github.com/Magicyu93/LLM-visualizer). To open one
  from the run summary, click a cell in
  [Tasks × runs](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=matrix&set=v112&group=fixed)
  or a task in
  [Run detail](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=detail&set=v112&run=v24i6_e4b_fixed129_r4).

[![Runs view: every full run on the 112 gradeable tasks, sorted by tasks resolved](docs/img/run_summary_runs.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=runs&set=v112&group=fixed)

| Two runs compared | Tasks × runs | A trace: two attempts, picker, graded |
|---|---|---|
| [![Overview: v24i6 against v16_a4](docs/img/run_summary_overview.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=overview&set=v112&run=v24i6_e4b_fixed129_r4&cmp=v16_a4_e4b_fixed129) | [![Tasks x runs matrix](docs/img/run_summary_matrix.png)](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=matrix&set=v112&group=fixed) | [![Trace of rich_3905 in the LLM Visualizer](docs/img/trace_viewer.png)](https://magicyu93.github.io/gemma-4-small-models/trace_viewer/?trace=v24i6_e4b_fixed129_r4/rich_3905__PASS.jsonl) |

## Results

Local scores are tasks resolved out of **valid 112**: the public tasks that grade correctly once their test
dependencies are fixed (`task_lists/gradeable_correct_deps.txt`).

| Build | Design | Local (one score per run) | Kaggle public score (58 tasks) |
|---|---|---|---|
| igor_v2 (public notebook) | one agent, stock tools | 11 | 0.12 with 31B |
| v13 | explore, plan, execute, submit | 17 | 0.08 with E4B |
| v16_a4 | one agent with shell helper commands | 16, 16 | 0.06 with E4B |
| **v24i6** | **two parallel attempts + picker** | **20, 19, 17, 22** | 0.06 with E4B |
| v24i5 | v24 with a 5-minute limit | (31B does not fit locally) | 0.10 with 31B |

The public score is tasks solved out of 58 (0.08 = 5). On the small-model leaderboard the top score was 0.12, and
0.08 placed about 200th of 1,650 teams.

## The final agent: [`submissions/v24i6_e4b`](submissions/v24i6_e4b)

- Two attempts run at once (ADK `ParallelAgent`), each in its own copy of the repository. Helper commands from a
  skill script (`search`, `view`, `tests`, `review`, `repro`) keep tool output short.
- From minute 4, the furthest attempt's patch is copied into `/workspace`, so the harness always has a patch to grade.
- If the patches are identical or only one attempt finished, that patch is taken. Otherwise a picker agent chooses
  between the two diffs (right in 67-70% of disagreements).
- The scripts work out their paths at run time, because Kaggle's no-Docker sandbox rewrites `/workspace` only in
  shell commands, not inside scripts.

Diagrams: [harness map](https://magicyu93.github.io/gemma-4-small-models/docs/harness_map.html),
[one task's life](https://magicyu93.github.io/gemma-4-small-models/docs/agent_flow.html).

## What I learned

1. **There is a plateau across designs.** One agent, planner-executor pipelines, reviewers and restarts all average
   12-17. Two runs of the same build differ by up to 5 tasks, so compare repeated runs, not single ones.
2. **Only a second attempt helped** (+3 tasks), mostly by making up for an attempt that went off track.
3. **A small model has no reliable "my fix works" signal**
   ([signal_exploration.md](docs/signal_exploration.md)).
4. **Long contexts cause loops.** Exactly repeated calls rise from 2% below 5k prompt tokens to about 50% above 10k
   ([context_length_findings.md](docs/context_length_findings.md)).
5. **E4B follows the last line of the latest tool result more than the system prompt**, so rules have to be enforced
   in code, not stated in the prompt.
6. **SWE-agent-style search, view and edit changes were neutral**
   ([swe_agent_search_experiments.md](docs/swe_agent_search_experiments.md)).
7. **Kaggle's environment differs from the obvious local one:** paths are rewritten only in commands, and only 47
   of 129 tasks grade with the shipped dependencies, 112 after fixes
   ([sandbox doc](docs/sandbox_env_and_verify_import.md), [task_validity.md](docs/task_validity.md)).
8. **On L4 GPUs, 31B is only 1.2x slower per task than E4B** and solves about twice as many tasks
   ([31b_runtime_study.md](docs/31b_runtime_study.md)).

Every finding with its evidence: [`docs/knowledge_base.md`](docs/knowledge_base.md), also the
[Knowledge base tab](https://magicyu93.github.io/gemma-4-small-models/results/run_summary.html#tab=kb).

## Reproduce

Needs Linux, an NVIDIA GPU with 12+ GB, Docker, zsh, [uv](https://docs.astral.sh/uv/), and the Kaggle CLI with
the competition rules accepted.

```bash
./setup.sh   # competition data, official wheels, .venv, sandbox images, fixed-dependency task folders
.venv/bin/python scripts/serve.py e4b --gpu 0 > vllm_e4b.log 2>&1 &   # E4B on port 8001
scripts/eval_fixed.sh e4b submissions/v24i6_e4b results/smoke_v24i6 --task-ids rich_3905 fastapi_14463
```

A full run (`--concurrency 4`, no `--task-ids`) takes about 3 h. The eval scripts regenerate
`results/run_summary.html` from local results, so back up the published copy first. More detail is in
[docs/local_eval.md](docs/local_eval.md). To submit a build, zip the contents of its folder. Set every `model:`
line to a competition model name, and leave out `.pyc` files.

## Repository map

| Path | What |
|---|---|
| `submissions/` | every agent version; each `agent.yaml` starts with what changed and why |
| `scripts/` | model server, eval scripts, run summary, and one folder per study |
| `docs/` | knowledge base, study write-ups, diagrams |
| `results/` | `run_summary.html` and each run's per-task results |
| `trace_viewer/` | static copy of the LLM Visualizer with the traces of 10 runs |
| `task_lists/`, `local_env/` | task sets, and the dependency fixes for local grading |

The docs are a lab notebook kept with an AI coding assistant; "the user" in them is me. The code is MIT licensed
(`LICENSE`). The competition harness, the data and the Gemma models keep their own terms and are not included
(`NOTICE.md`). Thanks to the competition hosts, and to the author of the public notebook behind `igor_v2`.
