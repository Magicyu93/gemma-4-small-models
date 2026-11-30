# v18 plan: A4 + an enforced test-suite run at the start

Written 2026-11-24. Status: **built** (`submissions/v18_e4b`), smoke running on GPU0.

## Idea (user)

Setup is already enforced as the first call, and it made the agent use the helper commands. Do the same for pytest:
run the existing test suite once at the very start, so the agent sees how this repo's test results look (the
command, the summary line, what a failure line looks like, which tests already fail) before it touches code.

v18 = v16 A4 (best v16 step: 17 and 18 of 129, 16 and 16 on valid112) + (1) a setup-only first agent so setup always runs, and (2) the
suite run inside setup. Everything else stays as in A4. The two parts are run together, not as two ladder steps:
part 1 is mechanical (judged by setup-first rate and failed calls, not score), and two full runs per step don't fit
before the 2026-12-02 deadline.

## What we already know

| Fact | Source |
|---|---|
| setup is the first call in 118/129 (r1) and 116/129 (r2) A4 tasks; 120/129 run it at some point | A4 logs |
| Whole suite on base: median 10 s, 116/129 under 20 s; requests 114 s, httpx 64 s (network-waiting tests) | `results/fullsuite/wide.json` (`base`) |
| Already failing on base (local fixed env): fastapi median 136, rich 8, requests 12, httpx 0; 127/129 tasks have >= 1 | same |
| No pre-model hook exists in a submission: setup's output is the earliest we can show anything | harness facts |
| Skill scripts never see the issue text, so the suite run can't pick issue-related tests by itself | harness facts |
| `tests` passes 64% of unresolved patches; helpers the model is not forced to use are ignored | signal bench, v16 lessons |
| v15/v17 had a whole-suite test scout (separate sub-agent), but inside a pipeline: no clean measure of its effect | v15/v17 |

Expectation: small effect on score. Fix quality, not test awareness, has been the ceiling (~50% of tasks touch the
gold function, ~14% solved). It's cheap (one existing call, ~10 s), so it's a fair single ladder step.

## Design

### Part 1: make setup really the first call (setup-only first agent)

The prompt alone doesn't enforce setup. In A4, setup was not the first call in 11 (r1) and 13 (r2) tasks; 8 and 9
tasks never ran it at all. Mostly the same tasks both times (fastapi_14360, 14794, 14099, 14077, 14262, 14583,
14873, requests_7205, rich_3130): the issue text sends the model straight to grep. The tasks without setup then
fail their calls:
- `view: command not found` (exit 127) up to 10 times per task (rich_3535). The prompt says "command not found =
  run setup", but the model never made that link.
- Function calls to tools that don't exist (`view`, `review` as tools: "Tool 'view' not found"), up to 5 per task.
- Bare `pytest` without the guard, which tests the installed package instead of /workspace (fastapi_14794 ran it 5x).

These tasks didn't score clearly worse (1/11 resolved in r1, 5/13 in r2, vs 16/118 and 13/116 for the rest), so this
is mainly about wasted calls. The other reason is v18 itself: with the suite inside setup, a task without setup also
gets no suite output.

Fix: the root agent becomes a `SequentialAgent` with two sub-agents (same shape the v17 pipeline used, so the harness
supports it):
1. `setup` agent: only tool is the skill (no `run_command`, no `edit_file`), short instruction: "Call
   run_skill_script with skill_name scripts and file_path scripts/setup.py. If it answers INVALID_ARGUMENTS, send it
   again with both arguments. Then reply with the single word READY." Small thinking budget (it needs no reasoning).
   Without a shell, its only possible actions are the setup call or a text reply.
2. `swe_agent`: A4 unchanged except the prompt section "First call: install the commands" becomes "The commands are
   already installed; the setup output above lists them and shows how this repo's tests run." (The "command not
   found = run setup" fallback stays, for the rare case where the setup agent replied without calling.)

ADK puts the earlier agent's events into the next agent's history (as "For context: [setup] ..." user text), so
`swe_agent` sees the setup output, including the suite summary. Check this in the smoke trace (the first request
of `swe_agent` must contain the suite lines). Cost: one extra model turn (~2-3 s) and one text reply.

Fallbacks if the SequentialAgent doesn't behave (setup agent loops, or `swe_agent` doesn't see the output): keep the
single agent and have setup print the suite result again as the first line of the first `search`/`view` output.

### Part 2: where the suite runs

Inside `setup.py`, after installing the commands. No new tool call, no new skill.

### What the suite runs

- The repo's test root (`tests/`, `test/` or `testing/`) on a clean copy of HEAD (`/tmp/swe/base`, the same
  `git archive` copy `tests` already builds, so no files appear in `/workspace` and the patch stays clean).
- The grader's way: `python3 -m pytest --import-mode=prepend`, `PYTHONPATH=` the copy, plus `-p no:cacheprovider
  -p no:randomly --continue-on-collection-errors -rfE --tb=no -q`.
- Caps: 40 s wall (`timeout 40`), `--timeout=5` per test when pytest-timeout is installed. If the cap cuts the
  run, report the outcomes printed so far (run with `-v` into a file, parse PASSED/FAILED lines as
  `scripts/eval/fullsuite/check.py` does) and say it was cut.
- Result saved to `/tmp/swe/suite.json`: command, seconds, status, passed/failed counts, failed ids.

### What the agent sees (target <= 15 lines, ~1.2k chars)

```
Installed shell commands for run_command: search, view, tests, review, pytest.
... (the existing 3 help lines)

=== Existing tests on the unchanged code (run the way the grader runs them, 12 s)
tests/: 2561 passed, 136 failed, 14 skipped in 11.8s
136 tests already fail before any change; they are not yours. Examples:
  FAILED tests/test_tutorial/test_sql_databases/test_tutorial001.py::test_create_item - ModuleNotFoundError: sqlmodel
  FAILED tests/test_openapi_examples.py::test_openapi_schema - AssertionError
Test ids look like tests/test_x.py::test_name; a failure line is FAILED <id> - <reason>.
To run your own: tests (related tests of your change), tests FILE, or tests FILE::TEST.
To see how the code you will change is used, run search --tests with its names and view one test.
```

Variants printed instead: no test folder; suite cut at 40 s (partial counts); pytest could not start (exit 4/5,
last 5 lines); all pass.

### Changes to `tests`

`tests` reruns failures on the original code to split NEW from already-failing. With `/tmp/swe/suite.json`
present and complete, failures already in the baseline are known without the rerun (saves up to 90 s per
`tests` call); the rerun stays for failures that aren't in the baseline (or when the suite was cut).

### Prompt (one sentence each, rest of A4 unchanged)

- "First call": "setup also runs the existing tests once on the unchanged code and shows how their results look and
  which tests already fail."
- Stage 4: "Tests listed as already failing in the setup output are not yours."

## Steps

1. Build `submissions/v18_e4b` = copy of `v16_a4_e4b` + SequentialAgent [setup, swe_agent] + `setup.py` suite run +
   `tests` baseline reuse + prompt lines. Check `find submissions/v18_e4b -name '*.pyc'` is empty; compile with
   `adk_submission.compile_submission` and a fake LLM, and check both sub-agents resolve the skill.
2. Offline, no model (after the GPU1 run ends, so the docker load doesn't disturb its timing): run `setup.py` in
   each task's agent container for all 129 tasks. Measure setup seconds, status (ok / cut / no tests / error),
   output length, and that `/workspace` has no changes after it. Target: median < 15 s, max <= 45 s, output <= 1.5k
   chars, 0 workspace changes.
3. Smoke on GPU0 (:8003): the usual 5 tasks (fastapi_14458 fastapi_11355 rich_4077 httpx_3672 requests_7205).
   Look for: setup is the first call in 5/5, `swe_agent`'s first request contains the suite lines, no bare
   `pytest` on the whole suite afterwards, no crash on requests. Add fastapi_14360 and fastapi_14794 (both skipped
   setup in both A4 runs) to the smoke.
4. Full runs, one per GPU: r1 GPU1 (:8001), r2 GPU0 (:8003), fixed129, 8 min / 100 calls as always.
5. Report from `results/run_summary.html` (regenerate first).

## Metrics (vs A4 r1/r2)

| Metric | Why |
|---|---|
| valid112 resolved, 2-run mean (A4: 16, 16 -> 16; all129 17, 18) | the score |
| setup first call (A4: 118, 116 of 129; target 129), `command not found` + unknown-tool errors (A4 r1: 33 + 13 in the skipping tasks) | part 1 |
| setup seconds, suite status counts | cost of the step |
| time to first edit, time-limit count | the 10-40 s must not turn into more time limits |
| `search --tests` + test-file views per task | did it make the agent look at tests (the "context" claim) |
| `tests`/`pytest` calls, tasks testing after their last edit, bare whole-suite pytest | did it change verification |
| context overflows, peak prompt | +~400 tokens in the first result |
| SEARCH / REASONING / EXEC labels | where any change lands |

Keep rule (as in v16): keep only if the 2-run valid112 mean holds or rises (>= 16 on valid112) and time limits don't rise by
more than ~3 per run. A mean within ±3 of A4 counts as no effect (noise floor ~6 for one run); then decide on the
mechanics metrics, and prefer the simpler A4 if they don't move.

## Risks

- Kaggle's sandbox has different deps (stock env: only valid47 gradeable), so the already-failing count there will
  differ; the text must not depend on the local numbers.
- fastapi's 136 failing tests are environment noise; showing them may make the agent chase them. Only 2 examples
  are shown, with "not yours".
- Slower Kaggle hardware: the 40 s cap bounds the worst case.
- Tests that write outside the repo (temp files, network): the copy and per-test timeout contain most of it.

## Open questions

1. Show a short slice of one related test (as a usage example) at setup? Not possible without the issue text; the
   plan leaves it to `search --tests`. Default: no.
2. Cap: 40 s (default) vs a shorter 20 s that cuts requests/httpx every time.

## Log

- 2026-11-24 build (user: "make sure the prompt is short"): `submissions/v18_e4b`. Root `SequentialAgent` ->
  `setup` (skill only, include_contents none, thinking 0, 37-word prompt) -> `coder` (A4 tools/skill/sampling,
  prompt 745 -> 361 words, ~512 tokens; the setup section is replaced by "the setup output above installed..."
  and the rest is A4 tightened). `setup.py` runs the suite (40 s cap, COLUMNS=250 so reasons aren't cut) and saves
  `/tmp/swe/suite.json`; `tests` treats failures listed there as old and reruns only the rest.
  Offline in the task containers (`scripts/v18/setup_check_build.py` + probe mode): fastapi_14360 9.8 s,
  rich_3130 4.4 s, requests_7205 40.1 s (cut, 21 tests run); ~730 chars of output; /workspace unchanged.
- Smoke: `results/v18_smoke.sh` (GPU0 :8003, 7 tasks incl. fastapi_14360/14794).
- Smoke 1 (`results/v18_e4b_smoke`, 7 tasks): 3/7 resolved (rich_4077, fastapi_14458, requests_7205); 2 time limits
  (fastapi_14360, 14794). Setup ran in 7/7; 0 `command not found` and 0 unknown-tool calls in the coder (A4 had them
  in 14360/14794/requests_7205). The coder's first prompt holds the setup output (first coder prompt 3.6-4.6k tokens
  with a ~250-token shorter system prompt); fastapi_11355's coder started with `search --tests`.
  Setup-agent problems: skill_name `setup` (2/7), list_skills calls, two setup.py calls in a row; ADK still gives it
  the task message despite include_contents none, so it wandered into the issue (requests_7205: 12 calls via
  load_skill_resource / run_skill_script on repo files; fastapi_14458: 5); every nudge reruns it (14794: 3 reruns).
  Fixes: prompt "you do not work on the issue", A4's exact two-argument wording, output_key `setup_status` +
  "{setup_status?} READY -> reply READY with no call", setup.py ends with "Setup done.". Smoke 2 = same 7 tasks.
- Smoke 2 (`results/v18_e4b_smoke2`): worse, setup ran in 2/7. The first agent (named `setup`, prompt saying "setup"
  4x, thinking 0) sent skill_name `setup` in 8/16 calls (A4's single agent: `scripts` in 243/257), gave up after
  two tries, and the coder then hit `command not found` (fastapi_11355: 16x; its fallback rule didn't work either).
  2/7 resolved (rich_4077, requests_7205), 1 overflow (httpx_3672). Fixes: agent renamed `prepare`, no "setup" in
  its prompt but the file path, state key `prep_status`, A4's sampling (thinking 2048), alias skill `setup`
  (`skills/alias/setup`, same files) so that name works too; setup.py ends with "All installed.".
- Smoke 3 (`results/v18_e4b_smoke3`): same 7 tasks.
- Smoke 3 (`results/v18_e4b_smoke3`): 1/7 (rich_4077), 3 time limits. With thinking 2048 and the longer "you never work
  on the issue" prompt, `prepare` worked on the issue through the skill tools (cat/ls/python as run_skill_script
  file_paths, load_skill_resource on repo files): fastapi_14458 and httpx_3672 never reached the coder (8 min, 60+
  calls in prepare), fastapi_14360 submitted from prepare. Skill name was right (`scripts`) though.
  Lesson: a first agent that sees the issue and has any tool works on the issue unless it is thinking-off and
  told one short thing. Smoke 4: smoke 1's one-sentence prompt + one-line READY check, thinking 0, name `prepare`,
  alias skill `setup`.
- Smoke 4 (`results/v18_e4b_smoke4`): 1/7 (rich_4077); 0 time limits. Setup ran in 6/7, prepare wandered <= 8 calls.
  fastapi_14360: prepare replied in text with no call, the coder then hit `command not found` 14x and never used its
  fallback. Same 7 tasks for A4: r1 2/7, r2 3/7; v18 smokes 3, 2, 1, 1: too few tasks to read a score, judge mechanics.
  Fix: `prepare_check`, a second copy of prepare with the same state key (READY -> no call; otherwise it runs setup),
  and the prompt puts the job first and the READY exception last. Smoke 5 = same 7 tasks.
- Smoke 5 (`results/v18_e4b_smoke5`): 3/7 (fastapi_14458, fastapi_14794, requests_7205; A4 r1 2/7, r2 3/7).
  Setup ran 7/7 (prepare 6, backstop caught httpx_3672); coder: 0 `command not found`, 0 unknown-tool calls.
  Left: skill_name `prepare` in 2 tasks (the model copies its agent name); prepare ignores the READY exception after
  nudges (fastapi_14794: setup.py rerun 5x, ~1 s and 1 call each); prepare wanders <= 8 calls.
  Fix: agents renamed `scripts` (first) and `setup` (backstop), both real skill names. Smoke 6 = same 7 tasks.
- Smoke 6 (`results/v18_e4b_smoke6`): 4/7 (fastapi_14360, fastapi_14458, requests_7205, rich_4077; A4 2/7, 3/7),
  0 time limits, 0 overflows. Setup ran 7/7 from the first agent; skill_name `scripts` in every call; coder 0
  `command not found`. Left: the first agent still wanders in 2 tasks (requests_7205: 10 calls; 14458: 4) and
  reruns setup.py after nudges (14794: 2 extra). **Build frozen for the full runs.**
- 2026-11-24 17:42: full run r2 started on GPU0 (`results/v18_gpu0_full.sh` -> `results/v18_e4b_fixed129_r2`;
  :8003, 32768 context, budget 100 calls / 8 min / 200 turns, coder thinking 2048 / max_output 5120). r1 (GPU1)
  waits for the user's go-ahead after `v16_a4t4096_e4b_fixed129` finishes.
- Correction 2026-11-24: A4's baseline is 17 and 18 of **129** (valid112 16 and 16, valid47 7 and 6); earlier
  lines here said "17/18 on valid112". Keep rule is now >= 16 on valid112 (2-run mean).
- A4t4096 (GPU1, thinking 4096 / max_output 7168) finished: 19/129, valid112 17, valid47 6; time limits 23 (A4 r1
  26), context overflows 7 (A4 r1 3: prompt limit 25,600 vs 27,648), no patch 7 (11). Within noise of A4.
