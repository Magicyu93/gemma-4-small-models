# SWE-agent-inspired changes: what was tested and what came of it (E4B)

Written 2026-11-28; sections 8 and 9 (in progress, planned) added the same day and updated at 20:40 UTC with the
Kaggle score of v24i6, the first emulation result and the locate-then-fix runs (section 8.3). Started when the user asked to look at the SWE-agent paper and repository for the design of
their search tools ("they spent lots of effort on designing the searching tools, so that those tools can be helpful").

All local numbers below are from the fixed-dependency environment (`scripts/eval_fixed.sh`), all 129 tasks per run,
scored on valid112 (`task_lists/gradeable_correct_deps.txt`), read from `results/run_summary.html`; every run listed
is complete. The model is `gemma-4-e4b-it-qat-w4a16-ct`. Run-to-run spread of a full run is about ±1.5 tasks, so a
single run cannot show a difference smaller than that.

## Summary

- Localization is where about half of the unsolved tasks are lost, so the question was a good one: in single-attempt
  runs 26 of 112 tasks never show a file that needs changing and another 21 never edit the right place.
- Our `search` already follows SWE-agent's main principle (a short, summarised, ranked result, not a dump of
  matches). What it lacked against their design: a complete file-level list, an in-file list of every match, and a
  file-name search.
- Offline, the additions do what they should: the right file is on screen for 74% of the agents' real first queries
  with our top 5, and for 87% with a 20-file list.
- In real runs the agent did not use the extra information. The right file was listed more often (59% to 66% for
  the first search) but opened hardly more often (74% to 77%), and viewing the right lines, editing near them and
  the score did not move.
- Four SWE-agent-derived changes were run in full: a longer file list, a per-file list of functions with matches, a
  smaller view window, and a line-range edit with a syntax guard. All four are neutral for this model on these tasks.
- A fifth change taken from their context finding, a locate agent followed by a fix agent with a clean history
  (v26), was built and run in full afterwards: 16 and 18 of 112, no better than the reference (section 8.3).
- Reading: SWE-agent's exhaustive lists help a model that reads the whole list and chooses well. E4B takes the first
  detailed entries and goes on from there. For this model the limit is what it chooses to open and how it fixes the
  code, not what the search shows.

## 1. What SWE-agent does

Sources: the paper (Yang et al., "SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering",
arXiv 2405.15793) and the repository `SWE-agent/SWE-agent` (files under `tools/search/bin`, `tools/windowed`,
`tools/windowed_edit_linting`; copies read into `results/ext_sweagent_src/`, read only).

### Search and navigation commands (from the code)

| Command | What it does | Output |
|---|---|---|
| `search_dir TERM [DIR]` | greps ONE exact term in every non-hidden file under DIR | `Found N matches for "TERM" in DIR:` then one line per file, `path (K matches)`, for every matching file; `No matches found for ...`; above 100 files only `More than N files matched for "TERM" in DIR. Please narrow your search.` |
| `search_file TERM [FILE]` | greps one term in one file (default: the open file) | `Line N:<text>` for every matching line; above 100 lines the same "narrow your search" message |
| `find_file NAME [DIR]` | finds files by name, shell wildcards allowed | `Found N matches for "NAME" in DIR:` and the paths |
| `open PATH [LINE]`, `goto`, `scroll_up`, `scroll_down` | a window of 100 lines | `[File: path (N lines total)]`, `(K more lines above)`, numbered lines, `(K more lines below)` |
| `edit N:M` ... `end_of_edit` | replaces lines N to M | runs flake8 on the result; a rejected edit shows the error, the would-be snippet, the original snippet, "Your changes have NOT been applied" and "DO NOT re-run the same failed edit command" |

The paper states the cap as 50 results; the current code uses 100 files / 100 lines.

### Design principles (paper, section 2)

1. Actions should be simple and easy to understand for agents.
2. Actions should be compact and efficient.
3. Environment feedback should be informative but concise.
4. Guardrails mitigate error propagation and hasten recovery.

### Their ablations (GPT-4 Turbo, SWE-bench Lite, 300 instances; default 18.0% resolved)

| Part | Variant | Resolved |
|---|---|---|
| Search | summarised (default) | 18.0 |
| | iterative (step through matches with next / prev) | 12.0 |
| | no search tool | 15.7 |
| File viewer | 30 lines | 14.3 |
| | 100 lines (default) | 18.0 |
| | whole file | 12.7 |
| Edit | with linting (default) | 18.0 |
| | without linting | 15.0 |
| | no edit command | 10.3 |
| Context | last 5 observations (default) | 18.0 |
| | full history | 15.0 |
| | without demonstration | 16.3 |

Other facts from the paper that matter here:

- Iterative search was worse than no search because agents "tend to look through every match exhaustively" and
  exhaust their budget.
- "Any attempt at editing has a 90.5% chance of eventually being successful. This probability drops off to 57.2%
  after a single failed edit."
- Of their unresolved trajectories, 52.0% are an incorrect or overly specific implementation and 23.4% are cascading
  failed edits. The share of wrong-file failures was not read from the paper (their Table 9).
- Observations before the last five are collapsed to one line each; an empty output is replaced by "Your command ran
  successfully and did not produce any output."

## 2. Our tools next to theirs

| SWE-agent | Ours before this work |
|---|---|
| `search_dir`: every matching file with its match count, capped | `search WORD ...`: BM25 ranking of the `.py` source files over all the words (plus a bonus for a file that defines a query name and a 0.3 penalty for `docs_src/`, `docs/`, `examples/`, `scripts/`, `benchmarks/`), the best 5 files, each with up to 5 matching lines and their enclosing function and its line range |
| `find_file` by name | none (the agent uses `ls`; the file path counts three times in the ranking) |
| `search_file` inside one file | `grep -n` (a wrapper around the real grep), or the outline that `view FILE` prints for a long file |
| 100-line window with line numbers | `view FILE START END`: at most 100 raw lines, no numbers (edit_file matches text, and numbered views hurt its `old_string`) |
| line-range edit with flake8 guard | the harness's `edit_file` (text match); our `review` flags syntax and other red flags afterwards |
| last 5 observations kept | not available: the harness owns the history (`include_contents: none` only limits it to the current turn) |

## 3. Where our tasks are lost (before any change)

### Failed stage per task (`scripts/eval/stages.py`, valid112, mean per run)

| Stage | Meaning | Single attempt (v23 r1, v19c r2) | Two attempts + picker (v24i6, 4 runs) |
|---|---|---|---|
| OK | resolved | 15.5 | 19.5 |
| FIX | the patch changes the right spot, tests still fail | 40.0 | 45.2 |
| RETRIEVE | no gold file was ever shown, aimed at or patched | 26.0 | 14.8 |
| LOCALIZE | edits never aimed at a gold function or gold lines | 21.5 | 31.5 |
| APPLY | aimed at the right spot, final patch does not change it | 7.5 | 0.2 |
| NO-EDIT | no edit attempt | 1.5 | 0.8 |

Caveat: for the two-attempt runs the stage script does not map the `w1/`, `w2/` path prefix of edits, so LOCALIZE is
overstated and APPLY understated there; the single-attempt column is the clean one. In it, 47.5 of 96.5 unsolved
tasks (49%) fail before the right place is edited and 40 (41%) edit the right place with a wrong fix.

### What the agent does with search (per agent, valid tasks with a source gold file)

| | v23 r1 (single attempt) | v24i6 r1 (per attempt, 448 attempts) |
|---|---|---|
| uses `search` | 96% | 100% |
| first search lists a gold file | 37% | 59% |
| any search lists a gold file | 56% | 72% |
| a gold file is viewed | 71% | 75% |
| an edit is aimed at a gold file | 66% | 67% |
| search listed a gold file, never viewed | 6% | 8% |
| gold file never listed nor viewed | 23% | 17% |
| calls per agent: search / grep, find, ls | 2.6 / 1.2 | 2.1 / 0.4 |

### Funnel per attempt (v24i6 r1 + r4, 448 attempts; `scripts/v24/funnel.py`)

| Step reached | Share of attempts |
|---|---|
| viewed a gold file | 74% |
| viewed the gold lines (a view range within 3 lines of a gold hunk) | 57% |
| an edit aimed at a gold file | 67% |
| a landed edit within 15 lines of a gold hunk | 48% |
| opened the gold file but never the gold lines | 18% |
| saw the gold lines but landed no edit near them | 10% |

So there are two separate gaps: about a quarter of attempts never open the right file, and another 18% open it and
never look at the right part.

## 4. Model-free evaluation of the search tool

Method: probe mode (`scripts/local_env/run_folders.py --mode probe`) runs a check script inside the real task
container without the model. The script imports the helper (`swe.py`), ranks the source files with `search`'s own
scoring and reports where the gold files rank. Queries: the agents' real FIRST `search` commands from four full runs
(v24i6 r1 and r4, v24f6 r1 and r4, both attempts): 891 queries over 112 tasks, each task weighted equally. Gold files:
the non-test files of the reference patch (all of them are `.py`; 81 of 112 tasks have a single gold file).
Folders: `results/search_eval` (ranking), `results/search_eval4` (exact lookups and ranking variants),
`results/search_eval5` (in-file).

### A gold file is among the top k files

| Query | top 1 | top 3 | top 5 | top 10 | top 20 | top 40 |
|---|---|---|---|---|---|---|
| agents' first queries, current ranking, all 112 | 49% | 65% | 74% | 83% | 87% | 90% |
| ... fastapi (60 tasks) | 42% | 60% | 72% | 87% | 91% | 94% |
| ... rich (46 tasks) | 53% | 68% | 73% | 77% | 81% | 82% |
| ... requests (5 tasks) | 84% | 94% | 100% | 100% | 100% | 100% |
| agents' first queries, without the docs/examples penalty | 45% | 61% | 65% | 75% | 81% | 85% |
| issue text: identifiers (backticked, CamelCase, snake_case, called names), first 12 | 38% | 49% | 52% | 58% | 62% | 62% |
| issue text: whole text as the query | 25% | 49% | 62% | 79% | 88% | 96% |
| issue text: title only | 32% | 55% | 71% | 84% | 89% | 89% |

`search` prints only the top 5. The issue text names a gold file path directly in 4 of the first 63 tasks checked.

### Sizing the candidate additions (top 5 unless stated)

| What the search would print | all | fastapi | rich |
|---|---|---|---|
| top 5 (today) | 74% | 72% | 73% |
| top 5 + a "defined in" line for every query name | 74% | 72% | 73% |
| top 20 (5 detailed + 15 as a one-line list) | 87% | 91% | 81% |
| top 20 + "defined in" lines | 87% | 91% | 81% |
| ranking: definition bonus 20 instead of 8 | 74% | 72% | 73% |
| ranking: definition bonus 40 | 74% | 72% | 73% |
| ranking: files that define a query name first | 74% | 72% | 73% |
| ranking: no bonus for plain uses | 73% | 70% | 73% |
| ranking: use bonus 4 instead of 1.5 | 75% | 73% | 73% |

Top 1 under the ranking variants: today 49%, definition bonus 20: 48%, defining files first: 46%.

Facts about the queries: a gold file defines one of the query names in 29% of queries (fastapi 20%, rich 38%), but
those files are already in the top 5; 46% of queries contain a name found in more than 20 files; 34% contain a name
found in no source file; a query's names are defined in 0.9 files on average.

### Inside the right file (812 cases where a gold file is in the top 5, 92 tasks)

| | all | fastapi | rich |
|---|---|---|---|
| one of the 5 displayed lines lies in the function to change (today) | 60% | 67% | 48% |
| some matching line lies in that function at all | 80% | 81% | 78% |
| that function has the most matching lines | 44% | 53% | 28% |
| ... is among the 3 functions with most matching lines | 57% | 67% | 39% |
| ... among the 5 | 63% | 69% | 51% |
| ... among the 8 | 70% | 71% | 67% |

For gold files of 800 lines or more: 56% (5 displayed lines), 63% (top 5 functions), 73% (top 8). Median gold file:
739 lines, 11 matching lines, 4 functions with a match.

### What the offline evaluation predicted

- A longer file-level list (SWE-agent's `search_dir` idea): the right file shown for 87% instead of 74% of first
  queries.
- A per-file list of all functions with matches (the `search_file` idea, grouped by function): the function to
  change pointed at in up to 80% instead of 60% of the cases.
- No gain from an exact definition lookup, from re-weighting the ranking, from dropping the docs penalty, or from
  building the query out of the issue text.

## 5. Builds tested with the model

All are built by `scripts/v25/build.py <name> 2 1 90 skipslow time=6 anysandbox <options>` on top of v24i6 (two
parallel attempts, each in its own copy of the repository, then a picker; 6-minute limit), so a difference in score
comes from the listed change alone.

| Build | Option | Change |
|---|---|---|
| v24i6 | (none) | reference: current search, 100-line view |
| v24n6 | `searchplus` (`scripts/v25/swe_searchplus.py`) | after the five detailed files: `Other files that match (number of matching lines): path (K), ...` for ranks 6-20 with K > 0; `Defined in other files: Name in path:line; ...`; `Not found in any source file: ...` |
| v24p6 | `searchplus searchfuncs` (`swe_searchfuncs.py`) | v24n6 plus, per file, `more matches in: def X, lines a-b (K); ...` for up to 8 other functions that hold matches |
| v24q6 | `view=50` | view window of 50 lines instead of 100 (prompt text adjusted) |
| v24k6 | `selfsubmit linefix` (`swe_linefix.py`) | line-range edit: a second view of the same lines of an unchanged file prints the lines with numbers and offers `setlines FILE FIRST LAST <<'EOF' ... EOF`, which replaces the lines and refuses a result that does not parse (v16's `cmd_edit`). Built on the self-submitting variant v24j6, not on v24i6 |

Container check of v24n6 on `fastapi_14458` (query `search Depends Security scopes hashable`), to show the format
of the new lines: `Other files that match ...: fastapi/params.py (3), fastapi/security/http.py (15), ...`,
`Defined in other files: Depends in fastapi/params.py:766; Security in fastapi/params.py:773` and `Not found in any
source file: hashable.` Correction: when this was first reported in the session, `fastapi/params.py` was described
as the file the fix belongs in. It is not: the reference patch for this task changes
`fastapi/dependencies/models.py`, which the ranking already shows fourth. The example only shows what the output
looks like; the sizing table above is the evidence for what the additions reach.

## 6. Results

### Scores and funnel per run

"v112" = resolved of the 112 valid tasks; "all" = of 129. Funnel columns are shares of attempts on valid tasks.

| Run | GPU | v112 | all | task time | first search lists gold file | any search | listed only in the new line | gold file viewed | gold lines viewed | edit aimed at gold file | landed edit near gold lines | search output (chars) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v24i6 r1 | faster | 20 | 21 | 274 s | 59% | 72% | - | 75% | 59% | 67% | 49% | 1381 |
| v24i6 r3 | faster | 17 | 19 | 263 s | 60% | 72% | - | 74% | 60% | 70% | 50% | 1624 |
| v24i6 r2 | slower | 19 | 21 | 297 s | 56% | 68% | - | 73% | 57% | 66% | 46% | 1575 |
| v24i6 r4 | slower | 22 | 23 | 300 s | 59% | 72% | - | 74% | 54% | 67% | 47% | 1503 |
| v24n6 r1 | faster | 17 | 19 | 255 s | 67% | 79% | 14% | 77% | 57% | 67% | 45% | 1863 |
| v24n6 r2 | slower | 21 | 23 | 304 s | 65% | 77% | 13% | 77% | 61% | 68% | 49% | 1936 |
| v24p6 r1 | faster | 19 | 21 | 257 s | 63% | 77% | 11% | 73% | 56% | 69% | 47% | 2256 |
| v24p6 r2 | slower | 16 | 17 | 302 s | 61% | 75% | 13% | 73% | 54% | 69% | 49% | 2330 |
| v24q6 r1 | faster | 19 | 20 | 264 s | 60% | 73% | - | 77% | 54% | 71% | 49% | 1588 |
| v24q6 r2 | slower | 19 | 19 | 304 s | 62% | 73% | - | 75% | 55% | 68% | 47% | 1646 |

Means: v24i6 19.5 (4 runs); v24n6 19.0 (2); v24p6 17.5 (2); v24q6 19.0 (2). None of the differences is outside
run-to-run noise.

### Averages of the funnel

| Step | v24i6 (4 runs) | v24n6 (2 runs) | v24p6 (2 runs) | v24q6 (2 runs) |
|---|---|---|---|---|
| first search lists a gold file | 59% | 66% | 62% | 61% |
| a gold file is viewed | 74% | 77% | 73% | 76% |
| the gold lines are viewed | 57.5% | 59% | 55% | 54.5% |
| a landed edit near the gold lines | 48% | 47% | 48% | 48% |

### The line-range edit (v24k6)

Background, from 4 full runs (1,032 attempts): 40% of attempts have a failed `edit_file`, 20% a streak of three or
more. Causes of the failures: `old_string` contains lines the attempt's own earlier edit removed 35%; it matches
several places 18%; its lines were in a view but spacing or line joins differ 26%; lines never shown 10%; path
without the attempt folder 5%; a missing argument 5%; old and new identical 2%. 204 attempts view the same lines
again after two or more failed edits; 139 of them never land another edit.

Replay of 20 such decisions, 3 samples each (`scripts/v24/replay_setlines.py`): as it was, the next call is
`edit_file` again in 49 of 60 (82%); with the hint, `setlines` in 24 of 60 (40%), 19 of them with line numbers
inside the viewed range.

Full runs of v24k6: 18/112 (18/129) on the faster GPU, 16/112 (17/129) on the slower (v24j6 without it: 21, 21 and
18, 16, 18). In the faster-GPU run the command was offered to 87 attempts and used by 7; of its 20 calls 3 applied,
11 were refused because the result would not parse, 6 gave another answer; attempts with a streak of failed edits
43 against 41 without it; no task was resolved through it.

## 7. What the results say

1. **Search exposure was improved as designed, and it did not matter.** With the 20-file list the right file was on
   screen in 7 more points of first searches, and in 13-14% of attempts only the new line showed it. The agent
   opened the right file in 3 more points of attempts (74% to 77%, inside noise) and nothing downstream changed.
   E4B acts on the first detailed entries of a result; a compact list further down is not used.
2. **The in-file function list did not move the "right lines viewed" step** (57.5% to 55%). The information was
   there (the function to change holds a match in 80% of the cases); the model did not pick it.
3. **The view window is not a lever between 50 and 100 lines** for this model. SWE-agent's finding that 30 lines
   and whole files are both worse was not retested at those extremes.
4. **A line-range edit is unsafe with this model.** More than half of its line replacements broke the syntax; the
   guard caught them, so no damage, but also no gain. This agrees with the earlier v16 A6 result (shell line edits
   instead of `edit_file`: the model stops editing).
5. **Why the outcome differs from the paper.** Their ablations are for GPT-4 Turbo, which reads a complete file list
   and chooses from it. Their own failure analysis also says that most unresolved cases are wrong implementations
   (52%) and cascading failed edits (23%), not search. For E4B the same two things dominate even more: 41% of our
   unsolved tasks edit the right place with a wrong fix, and 20% of attempts run into a streak of failed edits.
6. **What our search already had.** The principle their search ablation supports (a summarised, capped result
   instead of stepping through matches) is what `search` does. Our ranking puts a gold file first for 49% of the
   agents' queries and in the top five for 74%; no re-weighting improved it.

## 8. Run after the search experiments (state at 2026-11-28 20:40 UTC)

When this section was first written these were in progress. 8.1 and 8.3 are now complete; 8.2 is half complete.

### 8.1 Kaggle submission of v24i6: public score 0.06

- Submission 58998943, uploaded 2026-11-27 11:31 UTC, finished by 2026-11-28 19:50 UTC with **public score 0.06**,
  the same as v16_a4_e4b (0.06; earlier E4B builds 0.03-0.08). It completed inside the scorer's runtime limit with
  the 6-minute cap. Build: the reference build of this document (two attempts + picker, current search), with
  helper scripts that find the task's folders at run time.
- What it was meant to test: the harness has a second sandbox mode without Docker ("subprocess", with Kaggle paths
  written into its code) that rewrites `/workspace`, `/tmp` and `/usr/local/bin` only in shell command lines, not
  inside scripts. In an emulation of that mode the helpers of the earlier builds answer `search` and `view` with
  "No file ... under /workspace". v24i6 was the first submission whose helpers work there.
- Outcome: no change in the public score. The path problem is not what holds the Kaggle score down (8.2 says the
  same from the emulation), and the local gain of the two-attempt design (16.0 to 19.5 of 112) is below what the
  58 public tasks can show: one task is 1.7 points, 0.06 is three or four tasks.
- It did not test the search additions of this document: v24i6 has the current search.
- A further submission, `v24i5_31b` (the v24i6 design with the 31B model), was uploaded 2026-11-28 18:21 UTC
  through the scheduled-submit script, not by the session that wrote this document; pending at the time of writing.

### 8.2 Graded emulation of the no-Docker sandbox

- Setup: the harness runs as root inside a container with `--sandbox subprocess`; each task's virtual environment
  sees the host's packages, so pytest and rich's dependencies are provided as a host package folder
  (`results/subproc_emul/hostpkgs/site-packages`). Check: with the reference patches applied, 4 of 4 rich tasks grade
  as resolved there (`results/subproc_emul/gold_check`).
- Runs: the 39 valid rich tasks of the main rich folder, v24i6 on the faster GPU and v23 (the single-attempt build
  with fixed paths, like everything submitted before) on the slower one. Folders `results/subproc_emul/rich39_<build>`.
- First run, complete (39 tasks each, one run):

  | Build | Resolved in the emulation | Same tasks in Docker mode | Mean task time | Sessions at the time limit | Helper calls answered "No file ... under /workspace" |
  |---|---|---|---|---|---|
  | v24i6 (paths found at run time) | 4 of 39 | 6, 7, 6, 9 (four runs) | 284 s | 14 | 1 of 1,268 |
  | v23 (fixed paths, single attempt) | 4 of 39 | 7 (one run) | 412 s | 24 | 1,623 of 2,196 (74%) |

- What it shows so far: the old build really does lose its tools in this mode (three quarters of its helper calls
  fail, and it needs 45% more time), but it still solved as many tasks as the new one in this single run, through
  raw shell commands and `edit_file`. So the broken helpers explain slower, more wasteful runs; they do not by
  themselves explain a large drop in solved tasks. The expectation for the Kaggle score of v24i6 should be a
  modest gain, not a jump.
- v24i6 is below its Docker-mode level here (4 against 6-9). The two tasks it always solves in Docker mode and
  missed here (rich_2725, rich_4077) were ordinary wrong patches, and its test commands answered as they do in
  Docker mode (same shares of passes and failures, tracebacks from the attempt's own copy), so no mechanical cause
  was found; with 39 tasks and one run this can be chance. A second run of both builds, GPUs swapped
  (`results/subproc_emul/rich39b_<build>`), was stopped two thirds of the way by the machine's low-memory guard
  (the emulation container has no per-task memory limit, unlike the Docker sandbox) and not restarted: v24i6 3
  resolved of 27 graded, v23 2 of 25. Both runs together: the two builds solve about the same number of tasks in
  this mode.

### 8.3 Locate, then fix with a clean history (v26): no gain

The idea is the workable form of SWE-agent's "keep only the last five observations" (their +3 points): a submission
cannot trim the history, but it can start a fresh agent.

- Build: `scripts/v25/build.py v26_8_e4b 2 1 90 skipslow time=8 anysandbox split`. Each of the two attempts is two
  agents in a row: `locate_N` (shell only, no edit tool; prompt `scripts/v25/locate.md`) ends with three lines,
  `FILE:`, `LINES:`, `FIX:`; `attempt_N` then starts with a clean history, that note and setup's summary of what was
  viewed, and edits, tests and reviews as before. The helper asks the locate agent for its answer after 110 s, 10
  commands, or three views and 60 s. Picker design, 8-minute limit.
- Smoke test (6 tasks earlier builds usually solve): 6 of 6 resolved; every locate agent answered with a precise
  note in 36-82 s, and no edit of the 12 fix agents failed.
- Full runs (fixed env, all 129, complete):

  | Run | GPU | v112 | all | Mean task time | Sessions at the limit |
  |---|---|---|---|---|---|
  | v26_8 r1 | faster | 16 | 16 | 314 s | 32 |
  | v26_8 r2 | slower | 18 | 19 | 395 s | 50 |

  For comparison: v24i6 (6-minute limit) 20, 17 on the faster GPU and 19, 22 on the slower; the 8-minute picker
  builds before it (v24e, v24f) 19-21 on the faster GPU and 17-20 on the slower.
- What the agents did (share of attempts on valid tasks, r1 / r2):

  | | v26_8 | v24i6 for comparison |
  |---|---|---|
  | locate agent ended with a three-line note | 99% / 97% | - |
  | the note names a gold file | 66% / 62% | an edit is aimed at a gold file: 67% |
  | the note's lines are within 15 lines of a gold hunk | 41% / 43% | a landed edit near the gold lines: 48% |
  | fix agent landed an edit | 91% / 92% | - |
  | fix agent had a failed edit | 32% / 33% | 40% of attempts |
  | fix agent had a streak of 3+ failed edits | 21% / 19% | 20% of attempts |

- What it says: the mechanics work (the note is almost always written and the fix agent almost always edits), but
  neither step got better. The locate agent finds the right file exactly as often as before, and the fix agent,
  despite its short history, runs into streaks of failed edits exactly as often (20%). So those streaks are not
  caused by a long history; they come from re-editing text the agent's own earlier edit changed and from ambiguous
  or inexact `old_string`s (section 6). The split also costs time (a second setup call, the note), which shows in
  the sessions at the limit. Not pursued further.

## 9. Planned, not done

### 9.1 From SWE-agent's design

| Idea | Why it might help | Why it is not done yet |
|---|---|---|
| Show ranks 6-20 with the same detail as the top five (matching lines and their functions) | tells whether the agent ignored the extra files because of their position or because of the one-line form; the right file sits at ranks 6-20 for 13% of first queries | output grows from about 1,500 to 5,000+ characters per search, and this model degrades as its context grows; needs a full run on each GPU |
| In-file search as its own command (`search_file`: every matching line of one file, or `search NAME FILE`) | 18% of attempts open the right file and never view the lines to change; the function to change holds a match in 80% of the cases | the per-file function list (v24p6) already put that information into `search` and the agent did not use it; a separate command needs the model to call it |
| `find_file` (file-name search) | their trajectories start with it | agents here rarely look for files by name (0.4 `grep`/`find`/`ls` calls per attempt), and the path already counts three times in the ranking |
| "More than N files matched, narrow your search" instead of a result | their answer to result floods | our result is ranked and capped, so a refusal would remove information; 46% of queries contain a name found in more than 20 files, so it would fire often |
| Viewer extremes and line numbers (30 lines, whole file, numbered lines) | their ablation: 30 lines 14.3, whole file 12.7 against 18.0 | 50 against 100 lines made no difference here; numbered lines hurt `edit_file`'s text matching (v16 ladder: a numbered view raised distinct edit failures from 46% to 61%, which is why `view` prints raw lines) |
| Collapsing old observations (their last-5 rule, +3 points) | the largest known weakness of this model: past about 10k prompt tokens half of its calls repeat an earlier call (`docs/context_length_findings.md`) | DONE after this table was first written, as the locate-then-fix split: no gain, see 8.3 |
| A demonstration trajectory in the prompt (their ablation: 16.3 without, 18.0 with) | shows the intended order of commands once | DONE 2026-11-29 (v28i6, twelve lines of prose): worse on the quick benchmark, 16 and 15 of 24 against 19 and 18 without it; not taken to full runs |
| Their rejected-edit message (error, would-be result, original, "do not re-run") | cuts repeated failed edits | the message of a failed `edit_file` comes from the harness and cannot be changed; our `view` after a change already says which lines are the agent's own change |

### 9.2 Around these experiments

| Item | State |
|---|---|
| Decide the next Kaggle submission | v24i6 scored 0.06 (8.1); a 31B run of the same design is pending. Ready zips: `zips/v24i6_e4b` (submitted), `zips/v24j6b_e4b` (attempts submit themselves: about one task lower locally, 22-40% less run time). None of the search variants (v24n6, v24p6, v24q6) is proposed: they score the same as v24i6 |
| More runs of v24n6 / v24p6 / v24q6 | two runs each so far; more would only tighten "no difference" |
| Finish the second graded no-Docker emulation (8.2) | stopped by the low-memory guard at two thirds; restart only on request, and with a memory limit on the container |
| An evaluation set from other repositories | the hidden test uses other private repositories, and the two-attempt gain here is almost all on fastapi (5.9 to 8.7 resolved per run; rich 6.4 to 6.7). The Kaggle dataset `ozgung/g4-oodc` (186 tasks, 14 repositories) was named in the earlier plan; not downloaded, it needs the user's go-ahead and a day to build environments |
| Context-overflow crash | when one attempt loops on failed edits until its prompt exceeds the model's window, the session ends with an error and usually no patch is graded (2-5 tasks per run in the picker builds). Not fixed; the self-submitting builds avoid most of it |
| Early submits in the self-submitting builds | about 6-7 tasks per run end on a submit without a clean review; a hint-only fix (v24m6) did not reduce them because the prompt's "then call submit_patch" drives it |

## 10. Files

| What | Where |
|---|---|
| SWE-agent sources read | `results/ext_sweagent_src/` |
| Search additions | `scripts/v25/swe_searchplus.py`, `scripts/v25/swe_searchfuncs.py`, options `searchplus`, `searchfuncs`, `view=N` in `scripts/v25/build.py` |
| Line-range edit | `scripts/v25/swe_linefix.py`, option `linefix`; replay `scripts/v24/replay_setlines.py` |
| Funnel per attempt | `scripts/v24/funnel.py <run> ...` |
| Offline evaluations | `results/search_eval` (ranking, 112 tasks), `results/search_eval4` (definitions, ranking variants), `results/search_eval5` (in-file); each has `check.py`, `patches/` (queries per task) and `out/` |
| Container checks of the new output | `results/v24n_check`, `results/v24p_check`, `results/v24k_check` |
| Full runs | `results/v24{i6,n6,p6,q6,k6}_e4b_fixed129_r*`, summary in `results/run_summary.html` |
