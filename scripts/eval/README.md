# scripts/eval: run summary and standard evaluation

Everything that turns eval runs (`results/<run>/`) into `results/run_summary.html`, the one page for comparing runs.

| file | what it does |
|---|---|
| `run_summary.py` | Collects every run's results, the per-task diagnosis and the task properties into one JSON object and writes `results/run_summary.html`. `eval.sh` and `eval_fixed.sh` call it after every eval. Manual run: `python3 scripts/eval/run_summary.py` |
| `run_summary_template.html` | The page itself (layout, tabs, tables, charts); it renders everything from the embedded JSON. One task-set choice at the top (valid 112 / valid 47 / all 129) scopes every number. Three parts, chosen in the top row: **Across runs** (views Runs, 1 Task, 2 Localization, 3 Edit, 4 Validation, Failures, Budget, Tasks × runs; its control picks which runs are listed), **One run** (views Overview, optionally against a second run, and Run detail; its control picks the run) and **Knowledge base**. The views keep their link keys (`#tab=runs|task|loc|edit|val|fail|budget|matrix|overview|detail|kb`). The statement's example (given a runnable example, did the agent run it?) is in Runs (`ran given example`), Validation (columns), Overview (card), Run detail (the "Example given, not run" box and the `example in the statement` column) and Tasks × runs (cells: example run). A link can carry the view: `run_summary.html#tab=val&set=v112&group=fixed&run=<name>` |
| `kb.py` + `docs/knowledge_base.md` | The **Knowledge base** tab: the project's facts, rules, experiments and their outcomes, one entry per finding (`### [tag] title`, tags rule / fact / works / neutral / dead end / open; first paragraph = takeaway, the rest = evidence, `Source:` line). `kb.py` converts the file to HTML (no markdown package); the page adds the section list, search, tag filter and deep links (`#tab=kb&kb=<entry id>`, `#tab=kb&kq=<words>`). Scores are never typed: `{run:NAME}` and `{runs:NAME}` become live scores for the chosen task set. Edit the `.md`, then rerun `run_summary.py`; `python3 scripts/eval/kb.py` lists sections, tag counts and tokens with no run folder |
| `metrics.py` | The per-task diagnosis for any run (v0 and later): identified level 0-4, partial credit vs. the baseline, label + end + flags, budget, plus the stage columns of `stages.py` and the whole-suite regressions. Results are cached in `results/<run>/eval_metrics.json`. Quick text comparison: `python3 scripts/eval/metrics.py results/<runA> results/<runB> [--set valid112]` |
| `task_nature.py` | Pipeline stage 1, per task and independent of any run: solvable (gradeable, hidden names the tests need), clarity of the statement (0-3), reproducible example, plus the judged columns when `task_lists/task_judge.csv` exists. Writes `task_lists/task_nature.csv`. Manual run: `python3 scripts/eval/task_nature.py` |
| `judge.py` | The model-judged part of stage 1: `pack` writes the rubric and six batches of tasks under `results/.eval_cache/judge/`, a judge writes `out_<n>.json`, `merge` checks them and writes `task_lists/task_judge.csv` (explains 0-3, repro 0-2, locates 0-2, sufficient 0-3, with a reason per task). Done once on 2026-11-23 with Claude subagents as the judge |
| `repro.py` | The statement's example: when a task gives a runnable Python example (`ex_kind` runnable / partial / none, in `task_nature.csv`), does the agent run that example? Per task of a run: `ex_run` = first (ran it as given, at least 80% of its lines, before the first edit attempt) / late (as given, only after) / adapted (only its own rewrite of it) / never, with `ex_sim` (share of the example's lines it ran) and `ex_verdict`. It does not score reproduction tests the agent writes itself. Called by `task_nature.py` and `stages.py`. Review over all runs as text: `python3 scripts/eval/repro.py [--set all] [--tasks] [--matches]` |
| `stages.py` | Pipeline stages 2-4, per task of a run, called by `metrics.py`: localization (level shown to the model, level its edit attempts aimed at), edit (final patch vs. gold: level, recall, precision), validation (checks after the last edit, their verdict vs. the grader, regressions), and `stage` = the first stage that failed |
| `fullsuite/run.sh`, `check.py`, `wide.py` | Whole-suite regression check ("did the patch break other code?"): `fullsuite/run.sh base1 base2 gold <run> ...` applies each patch in the task's own container and runs the repo's whole existing test suite; `wide.py parse` writes `results/fullsuite/wide.json`, which `metrics.py` reads (`wide_broken`, `wide_of`). A test counts as broken when it passes on base twice, still passes with the gold patch, and fails with the run's patch; a set is reported only once all of its tasks have an output. `base1 base2 gold` are done once; to add a run: `scripts/eval/fullsuite/run.sh <run>`. About 10-15 minutes per set at `CONC=9`; uses the docker sandbox, so not next to a timed agent eval |
| `atif_events.py` | Parses a swegemma trace (`traces/trace_<task>.json`) into a flat list of calls/results/thinking events with authors and token usage. Also used by `scripts/phase_stats.py` and `scripts/v16/metrics.py` |
| `patch_targets.py` | The files, functions and lines a diff changes, resolved against the task's base snapshot. Caches: `results/.eval_cache/{targets,defs}.json` and `base/` (delete them to rebuild; the first pass reads every snapshot, about a minute) |
| `baseline.sh` | Reruns every task's test patch on the base code and on the gold patch in the current fixed env (`results/baseline/fixed_{empty,gold}`), for partial credit. It uses the docker sandbox, so don't run it during a timed agent eval |

How the pieces connect:

```
results/<run>/task_results.jsonl, traces/, patches/, test_outputs/
        │                         (atif_events.py, patch_targets.py)
        ▼
metrics.py (+ stages.py) ──► results/<run>/eval_metrics.json  (cache; key = VERSION + baseline + result files)
        │            ▲
        │            └── results/baseline/ (baseline.sh), else results/task_validity/runs/ (2026-11-16)
        ▼
run_summary.py ──► results/run_summary.html
        ▲
task_nature.py (tasks.jsonl, task_validity.csv, baseline, task_judge.csv) ──► task_lists/task_nature.csv
judge.py ──► task_lists/task_judge.csv          fullsuite/run.sh ──► results/fullsuite/wide.json ──► metrics.py
```

The pipeline, in the order the HTML page shows it:

| stage | question | measured from | levels / values |
|---|---|---|---|
| 1 task | solvable? clearly explained? example? | the statement, gold patch, test patch, validity check; a model judge with a rubric | rules: solvable yes / hidden / free / no; clarity 0-3; example none / error / code / python. Judged: explains 0-3, example 0-2, where 0-2, sufficient 0-3 |
| 2 localization | did it find where to work? | the trace: tool results (shown) and edit attempts, failed ones included (aimed) | file / function / lines |
| 3 edit | is the final patch in the right place, and right? | the patch vs. gold, the grader log vs. the baseline | file / function / lines; recall, precision; tests fixed / broken |
| 4 validation | does it run the example the statement gives, check its work, is the check right, did it break other code? | the code its checks ran vs. the statement's example; checks after the last successful edit vs. the grader; the whole suite with the patch applied | example run as given first / late, adapted only, never; checked; green / red vs. resolved; regressions in the grader's files and in the whole suite, and whether the agent saw them |

`stage` names the first stage a task failed at: RETRIEVE, NO-EDIT, LOCALIZE, APPLY, FIX (definitions in `stages.py`).

When you change the diagnosis logic in `metrics.py`, bump `VERSION` so cached runs are recomputed. The metric
definitions are in the docstring at the top of `metrics.py` and in the notes on the HTML page.
