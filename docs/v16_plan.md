# v16 plan: one agent, a better tool interface, measured one change at a time

Written 2026-11-22 from `docs/swe_agent_design_guide.html` (user: "forget the previous designs and redesign").
All earlier agents, prompts and pipelines (planner, todo, reviewer, explore/execute loop, required repro) are dropped.
Kept: eval infrastructure, measured components (v11 `find.py` ranking, the grader's pytest invocation) and harness
facts (no call syntax in prompts, no `.pyc`, `-qat-w4a16-ct` model name, `include_thoughts: false`, no text-only steps).

## Guide principles -> this contest

| Guide | Here |
|---|---|
| P6 simplest architecture: one agent + deterministic guardrails | One agent, no sub-agents. v8-v15 pipelines 11-17/112, single-agent v4 15/112, v13's 17 came with 57 overflows. |
| Controller = code | Not submittable (no callbacks/hooks). Guardrails live inside tools: a skill installs shell commands whose output carries budget, repeat and safety signals. |
| P3 agent-computer interface | Bounded numbered views, capped search, syntax-checked edits with auto-undo, short test output. |
| P1 + P2 localize before repair; retrieval | Lexical search + ranked symbol shortlist (v11 `find.py`: gold file top-3 82/128), then bounded reads. Graph/embedding tools off: data for only 34/129 tasks, embeddings degenerate (cos ~0.999). |
| P5 verification as evidence | Existing related tests run exactly like the grader, only NEW failures vs the original code reported. No mandatory self-written repro (v14: 6/96 valid). |
| P4 cost-aware stopping | Every helper prints a time / stage line ("edit now", "submit now"). |
| §07 instrumentation, failure taxonomy | Per-task metrics with a Search / Reasoning / Execution label. |
| §06 training last | No LoRA this round (deadline 2026-12-02; no team's E4B adapter beats noise). Keep traces for possible SFT. |

## The agent

- Tools: `run_command`, `read_file`, `edit_file`, `submit_patch`, `get_status`; from A1 one skill `scripts` with a
  no-argument `setup.py` (no-argument calls keep `skill_name`).
- `setup.py` installs into `/usr/local/bin` (sandbox runs as root) and writes a start-time marker:
  `search`, `view FILE START END`, `edit FILE START END` (heredoc, `ast.parse` check, undo on error),
  `tests [target]` (grader-identical pytest, new failures vs original only), `review` (diff + red flags).
  Every command ends with `[elapsed/8m · stage hint]`.
- Prompt ~600-800 tokens: find -> diagnose -> fix -> verify -> submit_patch. Arguments described in words,
  no copyable placeholders, no text-only steps.

## Experiment ladder (full 129, fixed env, compare valid112)

| Step | Change | Hypothesis / metric |
|---|---|---|
| A0 x2 | Minimal baseline: short new prompt, stock tools | Noise floor; first failure taxonomy |
| A1 | + setup, search, view, edit | Localization up, edit failures and overflows down |
| A2 | + tests, review | Fewer wrong submits, no test/config edits |
| A3 | + budget/stage lines, repeat notices | Fewer timeouts and stalls, earlier first edit |
| A4 (opt.) | + `note` command recording the hypothesis | Thoughts are stripped; does a persisted diagnosis help? |

A step is kept only if valid112 holds or rises AND its target metric improves. Each day's Kaggle slot gets the best
step so far.

## Measurement

`scripts/v16_metrics.py` per task: gold file viewed / edited, gold function edited, time to first edit, edits and
failed edits, diff size, test runs and new failures, repeated actions, end reason, overflow, taxonomy label
(Search: never touched a gold file; Reasoning: touched gold files, wrong fix; Execution: edit errors, timeout,
overflow, no patch). Scores only from `results/run_summary.html`.

## Order of work

1. A0 prompt -> 5-task smoke -> A0 full x2.
2. Helpers, tested offline in `swebench-sandbox:official` on ~5 snapshots (no model).
3. Metrics script; read A0 taxonomy to order A1/A2.
4. One full run per ladder step; daily submission.
5. Finals picked by ~2026-11-30.

Risk: hidden test = other private repos; nothing repo-specific in prompts or helpers.

## Log

- 2026-11-22, smokes (5 tasks: fastapi_14458 fastapi_11355 rich_4077 httpx_3672 requests_7205; diagnostic only):
  - A0 1/5, ran fine. Bare `pytest tests/` (whole suite, 130 s) despite the prompt.
  - A1 (shell edit/insert with heredoc) 0/5 then 1/5 after accepting quoted text: 24/40 and 21/27 edits failed. E4B sent
    `edit FILE A B` with no text (16x in one task), passed code as quoted `\n` strings, called a made-up `insert`
    function tool and fell back to `sed -i`: it wants edits as structured arguments. Repeated identical calls every
    ~13 s = the 1024-token thinking budget (27/33 back-to-back repeats had >= 1000 completion tokens).
  - A1b (search + cat -n numbered view, stock edit_file, no read_file) 3/5, no EXEC failures, 5/14 failed edits,
    13 repeats, peak prompt 17k. **A1b replaces A1**; A2b/A3b are built on it (A2/A3 kept only for the record).
  - A2b adds a `pytest` guard (/usr/local/bin/pytest -> python3 -m pytest on /workspace, refuses whole-suite runs);
    tests picks at most 2 files, 10 s per test, 90 s cap (A2 smoke: one test file took 136 s per run on requests).
- Queues: GPU1 (:8001) A0 r1 -> A1b -> A2b -> A3b full (each needs results/v16_<step>.READY); GPU0 (:8003) A2b and A3b
  smokes -> A0 r2. Thinking budget (1024 vs 2048) is the next candidate knob.
- A2b smoke 3/5: model never calls `tests` itself, it types `pytest`/`pytest tests`; 1 task skipped setup (then bare
  pytest ran for real, and it called a made-up `view` tool); one task repeated one grep 24x. Fixes: whole-suite
  `pytest` requests run the related tests; prompt "command not found = run setup"; A3b adds a grep wrapper noting
  identical repeats. A3b smoke (pre-fix build) 2/5, fewest repeats (10), median 132 s.
- All b-variants: view accepts 11-27 / 11:27 / FILE:11-27; prompt says the commands are shell commands, not tools.
- A1 thinking smokes: 1024 -> 2048 cut budget hits 29 -> 8, back-to-back repeats 26 -> 7. Added A1b-t2048 full run
  (GPU0, after A0 r2) as a controlled comparison with A1b.
- A0 r1 full (fixed env, complete): 10/112 (11/129). EXEC 43 (overflow 22, time 19), REASONING 41, SEARCH 18.
  Edits 691, failed 507 (499 old_string not found); 407/574 failed edits were exact re-sends of an earlier failed edit
  (the cut-thought loop). 983 repeated identical calls (v4 at thinking 3072: 341). Tests after editing in 82 tasks.
- Decision: remaining ladder runs at thinking_budget 2048. GPU1: A1b (1024, running) -> A2b-t2048 -> A3b-t2048.
  GPU0: A0 r2 -> A1b-t2048. Comparisons: A1b vs A1b-t2048 (budget), A1b-t2048 vs A2b-t2048, A2b-t2048 vs A3b-t2048.
- A0 r2 full (GPU0 :8003, complete): 16/112 (18/129). EXEC 50 (time 34, overflow 15), REASONING 29, SEARCH 17.
  Same config as r1 (10/112): 8 tasks solved by both, 18 by either. **Noise floor ~6 points on valid112** for one run;
  single-run ladder differences under ~5 are not evidence. Pooled A0 = 13/112.
- Confound: a v15 eval (not started by this session) has shared GPU1 :8001 since 02:03, overlapping A0 r1 and A1b.
- A1b (GPU1, 1024) 16/112; A1b-t2048 (GPU0) 16/112. Budget 2048 cut repeats 1014 -> 623, failed edits 799 -> 534,
  overflow 15 -> 7; time limits 22 -> 34 (GPU0 effect: A0 r2 on GPU0 also 34). **Keep 2048.** A1b vs A0 (13 mean)
  within noise; search top-3 gold file only 56/108, 41 missing. First-time edit failures in A1b: 127 text mismatch,
  59 copied cat -n line numbers, 38 literal \n, 26 multiple matches.
- Design from here: each step gets one run per GPU (GPU1 r1, GPU0 r2) so GPU speed cancels. GPU0 queue 5:
  A2b-t2048 r2 -> A3b-t2048 r2.
- 2026-11-22: user submitted v15 (local 19/112) for the day's Kaggle slot; v15 is the bar for v16 submissions.
- A2b-t2048 r1 16/112, r2 15/112; A3b-t2048 r1 15/112 (EXEC 37 vs A2b 46-48, but the saved tasks became REASONING).
  Plateau: every step 15-16. Time-limit tasks (A3b r1, 33) spend 58% of their time on failed edit_file calls; 24/33
  end with >= 7 failed edits in their last 8 calls. Unique edit failure rate: A0 read_file 46%, A3b numbered view 61%
  (1-line edits 29% vs 47%). First-time failures in A3b vs the original file: 98 whitespace-only, 66+ copied line
  numbers (some as literal \t), 30 multiple matches.
- A4 = A3b-t2048 with view printing raw lines under a "path lines S-E of N" header (prompt lines adjusted).
  GPU1: A4 r1 (replaced an A1b-t2048 r2 that was stopped after 15 min, moved to results/_aborted/). GPU0 queue 6:
  A4 r2 after A3b r2.
- A3b-t2048 r2 (GPU0) 12/112 -> A3b mean 13.5 vs A2b 15.5, A1b 16: A3b not kept on score (its EXEC drop did not convert). Removed 4 orphan containers from the stopped A1b-t2048 r2.

## Lessons so far (2026-11-22, A0-A3b complete, A4 running)

1. Noise dominates: identical A0 runs 10 vs 16/112, 8 tasks solved by both. Compare 2-run means, one run per GPU.
2. GPU speed changes outcomes: GPU0 (4070S) costs ~12 extra time limits per run. Kaggle hardware differs again.
3. Thinking budget is a real knob: a cut thought makes E4B re-send its last call; 2048 halves repeats and overflows.
4. E4B edits only through structured arguments; shell-text edits fail. Anything decorating view output (line numbers)
   is copied into old_string: tool output must be copy-exact.
5. Fixing execution failures does not raise the score: A3b's saved EXEC tasks became REASONING. ~50% of tasks touch
   the gold function, ~14% are solved: fix quality is the ceiling, not process.
6. Helpers the model is not forced to use are ignored or replaced (pytest instead of tests); verification already
   happened in A0 (71-82 tasks tested after editing), so the helpers mostly added time.
7. Localization is not the bottleneck: gold file seen 75-79% with or without search; search top-3 only ~55%.
8. Every v16 step lands at 13-16, like v4-v13 (15-17): stacking guardrails will not reach a clear gain.
