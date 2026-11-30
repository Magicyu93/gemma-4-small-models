# Signal plan (2026-11-22): measure "this patch does not fix it" signals before building a feedback loop

## Why
v16 A4 r2 (18/129, fixed env): on the 111 unresolved tasks, the last test signal after the final edit was PASSED in
56, no test in 31, a test run that ran nothing in 16, NEW FAILURES in 8. The `tests` helper runs *existing* tests;
the grader's test is new, so a correct fix and a no-op both pass them. 1/129 problem statements has a code block
(median 418 chars: PR titles), so there is no issue example to run. A stronger loop on today's signals would
mostly amplify "PASSED". Measure signals offline against graded patches first; wire in only those that pass.

## Signals (computed as the agent could at test time: no gold, no hidden tests)
| id | signal | model needed |
|---|---|---|
| S0 | `tests` helper verdict (pass / new_fail / old_fail_only / no related tests / could not run) | no |
| S1 | do those related tests execute the changed statements? (line tracing on the changed files) | no |
| S2 | probe diff: a model-written scenario script's output on the original code vs the patch (unchanged = flag) | probe |
| S3 | v15 assert repro (fails on base, passes patched) - comparison only | repro |
| S4 | NEW FAILURES false alarms = S0 on gold patches | no |

Bars for shipping a signal in swe.py: false alarms on gold/resolved <= ~10% and flags >= ~30% of unresolved.

## Tooling
- `scripts/task_validity/signal_bench/`: build.py (patch set + check.py with a submission's swe.py embedded),
  run.sh (run_folders.py --mode probe: apply patch in the agent container, run check, grade), analyze.py (S0/S1),
  analyze_s2.py (S2 from repro_probe outputs).
- `scripts/task_validity/repro_probe/build.py --patches <run>`: archived repros against an agent run's patches.
- Outputs: results/signal_bench/{gold,a4r2,s2_v15repro_gold,s2_v15repro_a4r2}/.

## Results (2026-11-22; fixed env; grades in the bench runs match the original A4 r2 run exactly, 18 resolved)
Patch sets: gold (129; 115 resolved in this env), A4 r2 agent patches (119 non-empty; 18 resolved, 101 not).
S2 probes = v15 planner repros (written to assert, not purpose-built probes), 123 tasks; A4 r2 overlap 113.

| signal | flags unresolved | flags resolved (false alarm) | note |
|---|---|---|---|
| S0 says PASS | 65/101 (64%) | 13/18 | the agent's main "done" signal is wrong on 64% of failures |
| S0 NEW FAILURES (as shipped) | 16/101 (16%) | 4/18 (22%) | fires MORE on resolved than unresolved |
| S0 NEW FAILURES minus flaky tests | 10/101 (10%) | 2/18 (11%) | flaky: requests TestTimeout::test_encoded_methods, rich test_rule_in_*table |
| S4 = S0 NEW FAILURES on gold | - | 16/115 (14%) | ~11 intended behaviour changes (test_patch updates that test), ~10 flaky |
| S1 changed lines not run by related tests | 29/101 (29%) | 4/18 (22%) | not a discriminator: related tests run the changed lines in 72/101 failures (gold 101/115) - tests are insensitive, not blind |
| S2 output unchanged, ungated | 74/96 (77%) | 8/17 (47%) | useless: all 8 false alarms are probes that do not test the bug (unchanged on gold too) |
| **S2 output unchanged AND probe runs the agent's changed function** | **32/96 (33%)** | **3/17 (18%)** | only discriminating signal; false alarms all rich |
| S2 on probes sensitive to gold (oracle) | 6/18 (33%) | 0/9 (0%) | precision is a probe-quality problem |
| union S0 (minus flaky) + S2 gated | 37/101 (37%) | 5/18 (28%) | flagged failures: WRONG-FIX 14, SEARCH 8, WRONG-SPOT 7, REGRESSION 7, PARTIAL 1 |

Probe quality: 31/123 (25%) of v15 repros change output between base and gold (v14: 29/96).
fastapi_5624: S0 pass, S1 reaches the function only, S2 n/a (its repro builds Dependant by hand and never runs the
agent's edit) - not caught by any signal today.
Resolved n is 17-18, so false-alarm rates are +-10 points.

### Conclusions
1. S0/S1 cannot say "your fix does not work": related existing tests run the changed code and pass either way.
   Fix them for honesty (below), not for catching wrong fixes.
2. The probe diff (S2, gated on reach) is the only signal that separates failures from fixes, and it is limited by
   probe quality (25% sensitive). Next: Step 2, purpose-built probes scored offline (target >= 50% sensitive to
   gold, false alarms on resolved <= 10%).
3. Ship-now swe.py fixes (cheap, no model dependency): rerun a new failure once on the patched code before
   reporting it; show the new failure's own traceback; 0 collected tests does not count as tested; PASS wording
   "these existing tests run your change but do not check the issue"; NEW FAILURES wording that allows an intended
   behaviour change ("if the issue asks for this change, the test encodes the old behaviour").

## Bugs found in v16 swe.py on the way
- `cmd_tests` "First failure" shows the first traceback block even when it is an old failure (`or i == 1`):
  requests_6644 got a network-test traceback under NEW FAILURES.
- `pick_tests` for fastapi/dependencies/utils.py picks tests/test_multipart_installation.py and
  tests/test_ambiguous_params.py (13 tests): import-based scoring favours files that import the module for
  unrelated reasons.
- pytest with 0 collected tests still sets the `tested` stage flag (fastapi_5624).

## Step 2 results (2026-11-23): purpose-built probes (P1) and swe.py honesty fixes (A5)
Runs (fixed env, 129 tasks, complete): `results/v16_p1_e4b_fixed129` (probe-writing only, 4 min, 40 calls;
submissions/v16_p1_e4b), `results/v16_a5_e4b_fixed129` (A4 + honesty fixes + `probe` command not installed;
submissions/v16_a5_e4b). Bench dirs: results/signal_bench/s2_p1probe_{gold,a4r2}/.

### P1 probe quality: no better than v15 repros
| | sensitive to gold (base != gold output) |
|---|---|
| v15 repros (assert style) | 31/123 (25%) |
| P1 probes (OBSERVED prints, no asserts, `probe` helper with loop guards) | 33/127 (26%) |
| P1 or v15, on the 121 common tasks | 46/121 (38%); both 16 |
Per repo P1: fastapi 21/66, rich 12/48, requests 0/13.
Why P1 probes are insensitive (127): 50 run clean AND reach a gold function but print the same on gold (wrong
scenario: e.g. fastapi_13713 is a feature PR, probe passes `external_docs=`, gold named it
`openapi_external_docs`; fastapi_11194 tries Form-then-File, the bug needs several files); 28 never reach gold code;
16 crash identically on base and gold (bad imports/syntax). 87/127 reach a gold function (v15 similar).
=> Prompt style does not move probe sensitivity; E4B's ceiling from a PR title is ~25%. Two independent probes
cover 38%, so diversity (several scenarios) helps more than "a better probe".

### P1 probe diff as a flag on A4 r2 patches (117 tasks: 18 resolved, 99 unresolved)
| flag | unresolved | resolved (false alarm) |
|---|---|---|
| P1 output unchanged, ungated | 72/99 (73%) | 11/18 (61%) |
| **P1 unchanged AND probe runs the agent's changed function** | **43/99 (43%)** | **6/18 (33%)** |
| v15 gated, same tasks | 32/99 (32%) | 3/18 (17%) |
| P1 or v15 gated | 50/99 (51%) | 8/18 (44%) |
| P1 on gold-sensitive probes (oracle) | 8/22 (36%) | 0/7 (0%) |
P1 false alarms: fastapi_14077, fastapi_14873, requests_7205, rich_2725, rich_3905, rich_4077.
=> Fails the shipping bar (false alarms <= 10%): a "your patch changed nothing, try again" loop would push the
agent off 1/3 of its correct fixes. Precision is only good on gold-sensitive probes, which the agent cannot
identify at test time.

### A5 (honesty fixes): 15/129 vs A4 17 and 18 (valid112 15 vs 16/16)
No A5-only wins; lost fastapi_14077, fastapi_14303 (edit_file "old_string not found" loops, ran out of budget),
rich_3006. The `tests` helper is called in only 6-13/129 tasks per run, so its fixes rarely fire. Treat as noise /
no effect.

### Biggest non-signal loss found on the way: edit_file failure loops
| run | tasks with >= 8 failed edits | failed edits total | tasks with no submit_patch |
|---|---|---|---|
| A4 r1 | 32 | 567 | 32 |
| A4 r2 | 22 | 382 | 31 |
| A5 | 29 | 573 | 35 |
~1/4 of tasks burn their budget on `old_string not found`. This is larger than anything a probe signal can reach.

### Decision
- Do not build A6 (probe stage + retry loop): no signal meets the bars.
- Next lever: edit mechanics (exact-text view for edit_file, line-range edit helper, stop/re-view after 2-3
  failed edits), measured by failed-edit loops and no-submit counts, then resolved.
