# Edit exploration (2026-11-23): can we stop losing tasks to failed edits?

Data: `docs/edit_plan.md`. Tool: `scripts/eval/edit_stats.py`. All numbers are from the fixed env, 129 tasks,
complete runs.

## Question
While checking the signal work (docs/signal_exploration.md), the traces showed that a quarter of the tasks spend
their budget on failed `edit_file` calls. If edits worked, would more tasks get solved?

| run | edits | failed | tasks with ≥ 8 failed edits | tasks with no successful edit | no submit_patch | resolved |
|---|---|---|---|---|---|---|
| A4 r1 | 853 | 638 (75%) | 34 | 10 | 32 | 17 |
| A4 r2 | 664 | 459 (69%) | 25 | 9 | 31 | 18 |
| A5 | 855 | 657 (77%) | 32 | 12 | 35 | 15 |

## Step 1: diagnose (A5's edits replayed on the original snapshots)
Each failed `edit_file` call was replayed against the file as it stood at that moment, rebuilt from the snapshot
and the earlier successful edits.

| finding | number |
|---|---|
| failures that re-send an edit that had already failed (same file, same old_string) | 452 of 658 |
| first failures: stale text (the agent's own earlier edit had already changed it) | 53 |
| first failures: ambiguous (the text occurs 2–130 times) | about 68 |
| first failures: near or partial copies of the real text | about 60 |
| after a failure streak ends in `view`, the next edit fails again | 68/127 (A4 r2: 43/97) |

- **Viewing the code again doesn't help.** The model re-types one or two lines slightly differently: `[:2]` as
  `[0:2]`, an extra escape backslash, a dict reflowed onto one line. edit_file already ignores whitespace and
  indentation differences, so these are real mismatches.
- **The harness can't be changed.** The tool list is fixed (run_command, edit_file, read_file, write_file,
  submit_patch, get_status, graph tools) and no callbacks are allowed. We can't change what edit_file says when it
  fails, or step in between two edit_file calls. The only output we control is what our own shell commands print.

## Step 2: choose a fix
- **The idea:** remove copying altogether. Edit by line range (`edit FILE START END <<'EOF' ...`), so the agent
  supplies only the new lines, and our own command handles the feedback and loop guards.
- **An earlier attempt:** A1 tried this and was dropped. Its smokes had empty edits, quoted `\n` text and parse
  failures, but they ran at a 1024-token thinking budget.
- **The A1-t2048 smoke** (5 tasks, today's 2048 budget) was never followed up. In it, shell edits were 15/26 ok,
  against 23% for edit_file in A5. E4B also writes heredocs reliably in a familiar pattern: 127/129 P1 tasks wrote
  `/tmp/probe.py` with `cat > ... <<'EOF'`. So the old verdict looked worth re-testing.

## Step 3: what A6 tried (submissions/v16_a6_e4b = A5 with edit_file removed)
- `view` numbers its lines again.
- `edit FILE START END <<'EOF'` checks that the file still parses. If not, it changes nothing and shows why, plus
  the current lines. It also prints the replaced lines and the new region with line numbers.
- Guards against loops and slips:
  - an edit without a heredoc gets a ready-to-modify command holding the current lines;
  - copied `NNN|` prefixes are stripped;
  - a template sent back unchanged is a no-op;
  - an identical repeat of an applied edit is refused.
- system.md: only the edit-related lines changed, with a fenced example.

**Smoke, 12 tasks** (the 7 worst A5 loop tasks and the 5 A1 smoke tasks):
- Edits: 11, failed 2 (18%), with no failure streaks. On the same tasks, A4 r2 failed 27 of 51 edits (53%).
- Resolved: 3/12, against 5/12 for A4 r2.
- Warning sign: 3 tasks never edited. They looped on `tests`/`review`, which only said "no changes yet". 1 task
  skipped setup and called `edit`/`view` as function tools.
- Response: when nothing has been edited, `tests` and `review` now say "You have not edited any file yet… make the
  fix with edit" and show the edit command for the last viewed file. The status line says "no edit yet: run edit
  … now".

## Step 4: results (two full runs)
| run | resolved | valid112 | edits failed | ≥ 8 failed edits | no successful edit | no submit_patch |
|---|---|---|---|---|---|---|
| A4 r1 | 17 | 16 | 75% | 34 | 10 | 32 |
| A4 r2 | 18 | 16 | 69% | 25 | 9 | 31 |
| **A6 r1** | **16** | 14 | 58% | 12 | **28** | 18 |
| **A6 r2** | **13** | 12 | 66% | 20 | **35** | 35 |

- **Distinct tasks solved across two runs:** A6 21 (8 in both runs), A4 23 (12 in both).
- **Only A6 solved:** fastapi_14349, fastapi_14851, rich_3521.
- **Only A4 solved:** fastapi_14301, fastapi_14458, fastapi_9425, requests_7205, rich_2725.

**Why A6 didn't win:**
1. **Freeing tasks from edit loops gained almost nothing.** 46 tasks had an edit_file loop (≥ 8 failed edits) in A4
   r1 or r2. A4 solved 1 and 1 of them; A6 solved 3 and 1. In 11 of them A6 never edited at all. These are mostly
   tasks the agent would get wrong anyway: the loop was a symptom, not the cause.
2. **A new, bigger loss: the agent stops editing.** The no-successful-edit count was 28 and 35 tasks, against 9–10
   with edit_file. That's 58 distinct tasks across both runs, 10 of which A4 had solved. In r1's 28:

   | Why no edit | Tasks |
   |---|---|
   | Ran setup but never even tried `edit` | 14 |
   | Called `edit`/`view`/`review` as function tools, which don't exist | 7 |
   | Tried `edit`, but every attempt broke the syntax and was undone | 5 |
   | Skipped setup | 2 |

   Instead of editing, they looped on `tests`/`review` despite the explicit reply "You have not edited any file
   yet… make the fix with edit" (rich_3676: about 50 times), or repeated one search 60 times (fastapi_14616).
3. **Line-range edits often break syntax.** 571 edits were undone across both runs:

   | Parse error | Count |
   |---|---|
   | Unexpected indent | 152 |
   | Invalid syntax | 95 |
   | X was never closed | 67 |
   | Unmatched X | 55 |
   | Unindent does not match | 41 |
   | Literal `\` after line continuation (quoted `\n` text) | 39 |
   | Unterminated string | 33 |

   Wrong indentation, and ranges that cut through bracketed statements.

**Decision:** A6 is not kept. A4 stays the best v16 step, and v15 (19/112) is still the overall bar.

## Lessons
1. **Diagnose by replay before fixing.** Replaying the edits showed the real cause: repeats and one-line copy
   slips, which a second view doesn't fix. Whitespace and line numbers were already handled. Without the replay we
   would have tuned prompts and whitespace again.
2. **For a small model, the form of a tool matters more than how reliable it is.** edit_file fails 70–77% of the
   time, yet the model keeps trying because the action is a structured call. A shell edit fails less often, but
   E4B avoids composing it and does nothing instead. A tool the model won't use is worse than a tool that often
   fails.
3. **Messages don't fix avoidance.** About 50 explicit "make the fix with edit" replies changed nothing. If the
   model won't take an action, more instructions won't make it. Change what's available instead.
4. **Small smokes can mislead.** The 12-task smoke looked great on edit metrics. Its 3 never-edit tasks were the
   real signal, but I patched them with a message rather than treating them as a warning. At 129 tasks they became
   28–35.
5. **Track "did it act at all" next to the failure metrics.** Failed edits, edit loops and missing submits all
   improved while resolved fell. The metric that moved the outcome was tasks with no successful edit.
6. **Check whether a loss is binding before fixing it.** Loop tasks were mostly hard tasks: fixing the loop freed
   about 1 task. A quick look at whether A4 got those tasks right when it did edit them would have predicted this
   before building A6.
7. **Re-testing an old negative result was right.** The A1 verdict was made at a different thinking budget, so
   checking it again made sense. The answer (E4B won't compose shell edits) now holds under both budgets, so don't
   try it again.

## What stays useful
- `scripts/eval/edit_stats.py`: edit outcomes, loops, no-edit and no-submit counts for any run, with both edit
  styles counted the same way.
- The replay classifier for edit_file failures (in the scratchpad; can be moved to scripts/eval if needed).
- swe.py's hardened `edit` (templates, repeat guard, parse check) is in submissions/v16_a6_e4b, if a fallback path
  is ever wanted.

## Options from here
1. **A7 hybrid:** keep edit_file as the main path and add recovery around it: `view` prints a ready line-range
   `edit` line, and a parse-failed line-range edit is re-indented automatically. It's cheap, but lesson 6 suggests
   little gain.
2. **Leave edit mechanics.** The v16 ladder has been flat at 13–18 for every step. Spend the remaining days (deadline
   Dec 2) on a different lever, e.g. build from v15 (19/112), or return to the RL/LoRA plan.
