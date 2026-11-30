# Signal exploration (2026-11-22 to 2026-11-23): can the agent tell that its fix does not work?

Data: `docs/signal_plan.md`, `results/signal_bench/`.

## Question
The goal was a stronger feedback loop: "this patch doesn't work, so try something else". A loop like that is only as
good as the signal that triggers it. So before building one, we measured, offline against graded patches, whether any
signal the agent could compute at test time separates wrong fixes from correct ones. Test time means no gold patch
and no hidden tests.

The starting point was v16 A4 r2: 18/129 resolved, fixed env. On its 111 unresolved tasks, the last test signal after
the final edit was:

| Last test signal | Unresolved tasks |
|---|---|
| PASSED | 56 |
| No test run | 31 |
| A test run that ran 0 tests | 16 |
| NEW FAILURES | 8 |

The agent was usually told everything was fine.

**Shipping bar for a signal:**
- It flags at least about 30% of unresolved patches.
- It flags at most about 10% of resolved or gold patches (false alarms). This side matters more, because every false
  alarm tells the agent to abandon a correct fix.

## What we tried

### Phase 1: signal bench on existing signals
**Setup:**
- Patch sets: A4 r2's 119 non-empty agent patches (18 resolved, 101 unresolved) and the 129 gold patches (115 resolve
  in this env).
- Each signal was computed in the real task container and joined with the grade of the same patch.
- Tooling: `scripts/task_validity/signal_bench/`.

| Signal | Flags unresolved | Flags resolved (false alarm) | Verdict |
|---|---|---|---|
| S0: `tests` helper says PASS | 65/101 (64%) | 13/18 | the agent's main "done" signal is wrong on 64% of failures |
| S0: NEW FAILURES (as shipped) | 16/101 (16%) | 4/18 (22%) | fires more on correct fixes than on wrong ones |
| S0: NEW FAILURES minus known flaky tests | 10/101 (10%) | 2/18 (11%) | too rare |
| S4: NEW FAILURES on gold | – | 16/115 (14%) | about 11 intended behaviour changes, about 10 flaky |
| S1: related tests don't run the changed lines | 29/101 (29%) | 4/18 (22%) | no separation |
| S2: v15 repro output unchanged by the patch | 74/96 (77%) | 8/17 (47%) | no separation |
| **S2 gated: unchanged AND the repro runs the agent's changed function** | **32/96 (33%)** | **3/17 (18%)** | the only signal that separates at all |
| Union of S0 minus flaky and S2 gated | 37/101 (37%) | 5/18 (28%) | too many false alarms |

**Key observations:**
- **Existing tests are insensitive, not blind.** The related tests run the changed lines in 72/101 failed patches and
  101/115 gold patches. They pass either way, because the grader's test is new. Test coverage is not verification.
- **No executable spec exists.** Only 1/129 problem statements has a code block; the median is 418 characters,
  essentially a PR title. So any scenario has to be invented by the model.
- **Probe quality is the bottleneck.** Only 31/123 (25%) of v15 repros change output when the gold fix is applied.
  When they do, the gated flag is precise: 6/18 unresolved flagged, 0/9 resolved.
- **The signal is possible in principle.** On fastapi_5624, no signal caught A4's wrong fix. A hand-written probe did:
  "OUTPUT UNCHANGED although your changed code ran (get_dependant)" on A4's patch, and "OUTPUT CHANGED" on gold.

### Phase 2: two attempts to fix it
**A5: honesty fixes in `swe.py`.** Built on A4, with `system.md` unchanged:
- A new failure is rerun once before it is reported, so flaky tests are dropped.
- A failure shows its own traceback.
- A run that collected 0 tests no longer counts as tested.
- PASS says the existing tests do not check the issue.
- NEW FAILURES allows that the issue may intend the behaviour change.
- `review` shows the last test run and the last probe result.

**P1: purpose-built probes.** A probe-only agent (4 min, 40 calls):
- It writes `/tmp/probe.py`, which calls public entry points and prints OBSERVED values, with no asserts.
- It runs the script with a new `probe` command. The command compares original vs patched output, checks whether
  the changed code actually ran, and has loop guards.
- The probes were then replayed offline against gold and against A4 r2's patches.

**Results (fixed env, 129 tasks, complete):**

| Experiment | Result | Compared with |
|---|---|---|
| A5 resolved | 15/129 (valid112 15/112) | A4 17 and 18 (valid112 16, 16) |
| P1 probes sensitive to gold | 33/127 (26%) | v15 repros 31/123 (25%); target 50% |
| P1 or v15 sensitive (121 common tasks) | 46/121 (38%); both 16 | – |
| P1 gated flag on A4 r2 patches | 43/99 unresolved (43%), **6/18 resolved (33%)** | v15 32/99, 3/18 on the same tasks |
| P1 gated flag, gold-sensitive probes only | 8/22 unresolved, 0/7 resolved | – |

**Why the P1 probes miss (127 probes):**

| Outcome | Probes |
|---|---|
| Run cleanly and call a gold function, but output unchanged by the fix | 50 |
| Never reach gold code | 28 |
| Crash the same way before and after the fix | 16 |
| Sensitive | 33 |

- Feature PRs can't be probed: the probe can't guess the API name gold chose (fastapi_13713: `external_docs=` vs
  `openapi_external_docs`).
- Bug PRs need a specific trigger that the title doesn't give (fastapi_11194).
- Requests: 0/13 probes are sensitive.

**Why A5 had no effect.** The agent calls `tests` in only 6–13 of 129 tasks per run, so the fixes rarely fire.
A5 solved nothing new. It lost fastapi_14077 and fastapi_14303 to `edit_file` failure loops (the harness's edit tool,
which A5 doesn't touch) and rich_3006 to a different edit.

**Found on the way:** `edit_file` "old_string not found" loops.

| Run | Tasks with ≥ 8 failed edits | Failed edits in total | Tasks with no `submit_patch` |
|---|---|---|---|
| A4 r1 | 32 | 567 | 32 |
| A4 r2 | 22 | 382 | 31 |
| A5 | 29 | 573 | 35 |

## Result
No signal meets the shipping bar. A retry loop on any of them would either fire on almost nothing, or push the
agent off a fifth to a third of its correct fixes. We did not build A6, the probe stage plus retry loop.

## Lessons
1. **Measure a signal against graded patches before building a loop on it.** Half a day of offline benchmarking
   showed that the planned loop would have amplified a wrong "PASS" or thrown away correct fixes. Building the loop
   first would have cost a 3 h run per variant, with ±3-task noise hiding the answer.
2. **For a retry trigger, precision on correct fixes matters more than recall.** With only about 15% of tasks
   resolved, a signal that wrongly flags 18–33% of correct fixes can easily lose more than it recovers. Agents
   rarely turn a "try again" into a correct fix.
3. **Passing existing tests says almost nothing.** They already run the changed code and pass for wrong and correct
   fixes alike. Only a new scenario can say "not fixed".
4. **E4B's scenario quality sits at about 25% sensitive, and prompt style didn't move it.** Assert-style repros and
   observe-only probes scored the same, because the limit is understanding the issue from a PR title. Feature
   requests are a hard ceiling, since names are chosen by the PR.
5. **Diversity beats polish.** Two independent probes covered 38% of tasks, against 26% for one, and they caught
   mostly different tasks. If probes come back, ask for several different scenarios, not one better one.
6. **Check usage before improving a tool.** The `tests` fixes were correct but almost unused. Traces showed a
   bigger, simpler loss: `edit_file` loops in about a quarter of tasks.
7. **Mind the noise.** With 129 tasks, runs vary by ±1–3 resolved. With 17–18 resolved patches, false-alarm rates
   carry about ±10 points, so compare resolved sets and mechanisms, not just totals.

## What stays useful
- `scripts/task_validity/signal_bench/` (build, run, analyze, analyze_s2) and `repro_probe/build.py`
  (`--patches`, `--agent-targets`, `--name`). Use them to score any future signal offline in about 1 h, with no
  model server.
- The A5 `swe.py` fixes and the `probe` command (submissions/v16_a5_e4b). They're honest and harmless, and the base
  for any later probe work.

## Next
Edit mechanics:
- `view` prints exact text that can be pasted into `edit_file`.
- A line-range edit helper, so the model doesn't have to reproduce old text.
- After 2–3 failed edits, tell the agent to view the file again.

Measure failed-edit loops and missing submits first, then resolved.
