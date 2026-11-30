# v15 plan: the repro serves localize -> diagnose -> validate

Written 2026-11-21 after measuring v14 (`results/v14_e4b_fixed129`, 13/129 resolved, fixed env) against the
reference (gold) patches. Structure unchanged: explore (test_scout || locator) -> planner -> execute_loop (executor)
-> submitter.

## Why (v14 measurements)

| Stage | v14 |
|---|---|
| Repro written | 97/129 (planner never wrote one in 33; 24 planners made zero tool calls: calls written as text) |
| Repro skill calls | 48 used `file_path: /tmp/repro.py` and failed; 40 ran before the file existed |
| Localization: agent patch touches a gold-changed file | 83/129 |
| Repro output differs between original code and gold | 17/96 (78/96 never run the changed code) |
| Repro valid: fails on original, passes with gold | 6/96 (3 resolved) |
| check PASS that resolved | 11/54; check FAIL that resolved 2 (bad repro `fastapi_14458`, expected test break `fastapi_14492`) |

The repro rarely reached the bug, so it could not localize, diagnose or validate. 31 of the 46 repros that failed
both before and after gold raised the error in their own code (SELF-ERROR).

## Changes

1. **`/tmp/trace.py`** (`rtrace.py`, installed by the locator's `install.py` and the scout's `suite.py`; run by the
   planner with `run_command`, no skill call): runs `/tmp/repro.py` on a clean copy of the original code with
   `sys.setprofile` call tracing. Reports RESULT (REPRODUCED / NOT REPRODUCED / SELF-ERROR / MISSING NAME /
   ENVIRONMENT ERROR / BROKEN / TIMED OUT), REACH per todo item (`FILE` `NAME` ran or not), the repository functions
   that ran, the output, a VERDICT (REPRO OK only when it reproduces and reaches the todo code) and a NEXT hint.
2. **Planner** (`plan_loop`: LoopAgent, 2 rounds; reruns when the answer has no `REPRO:` line): builds the repro from
   the issue's example or a related test's setup (no mocks, prints `OBSERVED:`), runs trace.py, up to 2 rewrites,
   answers PLAN + DIAGNOSIS (OBSERVED / EXPECTED / CAUSE) + TODO + REPRO verdict.
3. **check.py**: repro gate only when trusted (reproduced + reaches the todo code, not a self-error); repro output
   before/after shown as a diff; expected test breaks become a WARNING when the trusted repro passes with the patch;
   `PASS (verified ...)` vs `PASS (not verified ...)`; deadline capped by the task's time left (skill scripts get
   `min(240 s, time left)`: the 25 s kill in `httpx_3672` was the 8-minute budget running out).
4. **Executor**: prompt only (DIAGNOSIS is the spec; new check output).

## Measurement (offline, against gold; `scripts/task_validity/repro_probe/`)

- `build.py` + `run_probe.sh` + `analyze.py`: per task, the run's final repro on the original code and with gold,
  traced against the gold-changed functions. Metrics: written, reach_fn, sensitive, valid, trace-OK precision.
- `build_check_replay.py`: old vs new check.py in the same container on gold patches (false FAILs) and on a run's
  patches (PASS precision vs `resolved`).
- A planner-only variant can score repro quality without the executor.

## Milestones

M0 measurement baselines -> M1 check.py replay -> M2 trace.py + planner (smoke, planner metrics) -> M3 full 129 run
(report from `results/run_summary.html`). Decision after M2: if valid repros stay below ~15/96, use the repro for
reach/diagnosis only and validate with the output diff and existing tests.

Risks: planner time inside the 8-minute budget; output diffs from timestamps/addresses (normalized); overfitting to
fastapi/rich (the hidden set is other private repos: keep prompts and hints generic).

## Results so far (2026-11-22)

- **M0** (v14 repros, traced against gold-changed functions, 96 probed): reach_file 70, reach_fn 55, output sensitive
  to gold 29, valid 6. Correction of the table above: most repros do reach the changed code; they assert the wrong
  thing (24 reach it and pass). Trusted rule (reproduced + reaches todo code): 17 trusted, 5 valid.
- **M1** check replay (same container, old vs new check.py):
  - gold patches, 112 gradeable: false FAIL 54 (old) -> 34 (new). Of the new check's FAILs: 14 old tests failing on
    an assert (expected behaviour change), 4 source errors, 13 bad trusted repros.
  - v14 agent patches: PASS -> resolved 11/45 (old) -> 12/60 (new); verified PASS 1/3 resolved; the repro gate
    failed 11 unresolved patches and no resolved one.
- **Smoke 2** (10 tasks): 4/10 resolved; 4 planners made zero tool calls; fastapi_11355 trusted a repro that
  asserted on a Mock class.
- **Enhancements after smoke 2**: assert-only test breaks (every failure an assert inside a test file) are a WARNING,
  not a PROBLEM; repros that mock or patch are never trusted (trace.py verdict THE SCRIPT MOCKS OR PATCHES CODE);
  every trace.py outcome prints a VERDICT line; planner first call is `python3 /tmp/trace.py`; plan_loop repeats a
  plan only when it has `REPRO: VERDICT:` or `REPRO: NONE`.
- **Smoke 3** (same 10): 3/10 resolved (noise level vs 4/10); 10/10 planners made tool calls, 9/10 wrote a todo
  list; 1/10 plan_loop second round replaced a good plan with filler (fastapi_13537).
- **M3**: full 129 run `results/v15_e4b_fixed129` started 2026-11-22.
- **M3 result** (`results/v15_e4b_fixed129`, from `results/run_summary.html`): 21/129 resolved (19/112 gradeable,
  10/47 valid47); v14 13/129. Gained 10, lost 2 (fastapi_14458, requests_7315). 33 errors: 31 litellm
  ContextWindowExceeded, all in the executor (it starts at 10-21k prompt tokens; replayed thinking adds 25-45k chars),
  0 of them resolved; 2 session timeouts.
- **Repro quality, v15 vs v14 (M0)**, offline against gold: written 123 vs 97; reach_fn 73 vs 55; sensitive 31 vs 29;
  valid 11 vs 6 (6 of the 11 resolved); trace REPRO OK 34 vs 17, of which valid 8 vs 5.
- **Check**: verified PASS 15 -> 4 resolved; unverified PASS 58 -> 15; FAIL 39 -> 2.
- **v17 = v15 with thinking off** (`thinking_budget: 0`, `include_thoughts: false` in all sampling yamls;
  `results/v17_e4b_fixed129`): 15/129 (14/112, 7/47) vs v15 21/129. Median task 154 s vs 277 s. edit_file failures
  690/853 (81%) vs 411/653 (63%); empty patches 42 vs 16; planner trace.py runs 99 vs 228; context overflows 35 vs 31
  (the reasoning moves into visible text, which stays in the history: 239k vs 141k executor text chars). Keep thinking on.
- **v15 replicate** (`results/v15_e4b_fixed129_r2`, same submission, same GPU1 server): 15/129 vs r1 21/129;
  both 10, either 26. Context overflows 42 (r1 31). So v17's 15/129 is within v15's own spread: thinking on/off is
  not distinguishable from noise on the score; v17's mechanics were still worse (edit failures, empty patches).
