# Edit plan (2026-11-23): stop losing tasks to failed edits

## Why
The signal work (docs/signal_exploration.md) found a larger, simpler loss. Counted with
`scripts/eval/edit_stats.py`, fixed env, 129 tasks:

| run | edits | failed | tasks with ≥ 8 failed edits | tasks with no successful edit | no submit_patch | resolved |
|---|---|---|---|---|---|---|
| A4 r1 | 853 | 638 (75%) | 34 | 10 | 32 | 17 |
| A4 r2 | 664 | 459 (69%) | 25 | 9 | 31 | 18 |
| A5 | 855 | 657 (77%) | 32 | 12 | 35 | 15 |

## Diagnosis (A5, edits replayed on the snapshots)
- **Most failures are repeats.** 452 of the 658 failures re-send an edit_file call (same file, same old_string) that
  had already failed.
- **First failures are copy slips.** 53 use stale text: the agent's own earlier edit had already changed it. About
  68 are ambiguous (the text occurs 2–130 times). About 60 are near or partial copies.
- **Viewing again does not fix it.** After a streak of failures ends in a view, the next edit fails again in 68 of
  127 cases (A4 r2: 43/97). The model re-types one or two lines slightly differently, e.g. `[:2]` as `[0:2]`, an
  extra escape backslash, or a dict reflowed onto one line. edit_file already tolerates whitespace and indentation
  differences, so these slips are real mismatches.
- **The harness can't be changed.** Its tools are fixed (run_command, edit_file, read_file, write_file,
  submit_patch, get_status, graph tools), and no callbacks are allowed. edit_file's error text ("check whitespace,
  indentation") can't be changed or intercepted.

## Why line-range edits again
- A1 (shell `edit FILE A B <<'EOF'`) was dropped after smokes at a 1024-token thinking budget: empty edits, quoted
  `\n` text, parse failures.
- The A1-t2048 smoke (5 tasks, 2048 budget) was never followed up. In it, shell edits were 15/26 ok, 8 sent without
  a heredoc and 3 parse errors that were undone safely. That is 58% success, against 23% for edit_file in A5.
- E4B writes heredocs reliably when it knows the pattern: 127/129 P1 tasks wrote /tmp/probe.py with
  `cat > ... <<'EOF'`.
- Line ranges remove copying altogether. The agent supplies only the new text.

## A6 = A5 with edit_file replaced (submissions/v16_a6_e4b)
- agent.yaml: tools are run_command, submit_patch and get_status (edit_file removed). setup.py also installs
  edit, insert and undo.
- `view` numbers its lines again (`  120| code`). A4 had removed the numbers because they were being copied into
  old_string; with no old_string, that no longer matters.
- `edit FILE START END <<'EOF'`:
  - checks that the result parses (otherwise it changes nothing and shows the would-be text and the current lines);
  - prints the replaced lines and the new region with line numbers;
  - accepts the range forms `8-9`, `8:9` and `FILE:8-9`.
- Loop and slip guards:
  - With no heredoc, it prints a ready command holding the current lines, so the model edits text it can see
    instead of text it recalls.
  - `NNN|` prefixes copied into the new text are stripped.
  - A template sent back unchanged is a no-op, with a message saying so.
  - An identical repeat of an applied edit is refused rather than applied twice. The key is stored with the file
    state after the edit.
- system.md: only the tool sentence, the view line and Stage 3's edit bullet change, the last with a fenced example.

## Measure
1. Smoke on 12 tasks: the 7 worst A5 loop tasks and the 5 A1 smoke tasks. Fair baseline on the same tasks:
   A4 r2, with 51 edits, 27 failed (53%), 5 resolved. A5 on them (94% failed) is biased by how the tasks were
   picked.
2. Full run with 129 tasks. Target metrics: failed-edit share, tasks with ≥ 8 failed edits, tasks with no
   successful edit, no submit_patch. Keep A6 if resolved holds or rises, against A4 at 17/18 (noise ±3).

## Risks
- An unquoted `<<EOF` lets the shell expand `$` and backticks and eat backslashes in the new code. This can't be
  detected afterwards; the prompt and the template always use `<<'EOF'`.
- Stale line numbers after an edit shifts lines. The edit output prints the new numbers and says how far the later
  lines moved.

## Smoke result (2026-11-23, results/smoke_v16_a6_e4b, 12 tasks)
- Edits: 11, of which 2 failed (18%). Both were parse errors that were undone, and the next edit fixed them.
- No edit loops: 0 tasks with ≥ 5 failures in a row, 0 empty heredocs, 0 unquoted `<<EOF`, 0 refused repeats.
- Resolved 3/12: fastapi_14303, rich_3521, rich_4077. On the same tasks A4 r2 resolved 5/12 and A5 2/12. n is too
  small to compare.
- New failure 1: 3 tasks never edited (rich_3061, rich_3486, fastapi_14077). They looped on `tests`/`review`, which
  only said "no changes yet" (rich_3486 ran review 19 times). Fixed after the smoke: tests and review with no edit
  now say "you have not edited any file yet" and show the edit command for the last viewed file, and the status line
  says "no edit yet: run edit FILE START END <<'EOF' now".
- New failure 2: fastapi_14873 never ran setup, then called `view` and `edit` as function tools ("Tool 'edit' not
  found"). Skipped setup happens in 9–13 of 129 tasks in A4/A5 too, but those runs could still fall back on
  edit_file; in A6 those tasks can't edit. This is the A6 risk to watch in the full run.
- Full runs started: results/v16_a6_e4b_fixed129 (:8001) and results/v16_a6_e4b_fixed129_r2 (:8003), both at
  concurrency 4.

## Full-run result (2026-11-23): A6 does not beat A4. Not kept.
| run (fixed env, 129, complete) | resolved | valid112 | edits failed | ≥ 8 failed edits | no successful edit | no submit_patch |
|---|---|---|---|---|---|---|
| A4 r1 | 17 | 16 | 638/853 (75%) | 34 | 10 | 32 |
| A4 r2 | 18 | 16 | 459/664 (69%) | 25 | 9 | 31 |
| A6 r1 (:8001) | 16 | 14 | 318/547 (58%) | 12 | **28** | 18 |
| A6 r2 (:8003) | 13 | 12 | 402/613 (66%) | 20 | **35** | 35 |

Across the two runs, A6 solved 21 distinct tasks (8 in both) and A4 solved 23 (12 in both). Only A6 solved
fastapi_14349, fastapi_14851 and rich_3521. Only A4 solved fastapi_14301, fastapi_14458, fastapi_9425,
requests_7205 and rich_2725.

### What happened
- **edit_file loops were reduced.** Tasks with ≥ 8 failed edits went from 25–34 to 12–20.
- **A new loss: tasks that never edit.** The agent never makes an edit in 28 and 35 tasks, against 9–10 with
  edit_file. In r1's 28:
  - 14 ran setup but never even tried `edit`. They looped on tests/review although every reply said "You have not
    edited any file yet… make the fix with edit" (rich_3676: about 50 times), or repeated a search 60 times
    (fastapi_14616).
  - 7 called non-existent tools (`edit`/`view`/`review` as function tools).
  - 5 tried edit and every attempt was undone.
  - 2 skipped setup.

  E4B avoids composing a multi-line shell command for the edit itself. It wants a structured edit tool, which
  confirms the A1 finding at the 2048 budget too.
- **Line-range edits often break syntax.** 571 parse-undone edits across both runs:

  | error | count |
  |---|---|
  | unexpected indent | 152 |
  | invalid syntax | 95 |
  | X was never closed | 67 |
  | unmatched X | 55 |
  | unindent does not match | 41 |
  | literal `\` after line continuation (quoted `\n` text) | 39 |
  | unterminated string | 33 |

  So the model gets indentation wrong and picks ranges that cut through bracketed statements.

### Lessons
- Removing the structured edit tool costs more than its failure loops: a model that can't comfortably express the
  action stops acting.
- Fix-rate metrics (edit failures, loops) improved while resolved fell. Always check "did the agent act at all".
- Any further edit work should keep edit_file as the agent's main edit path, and only add recovery around it. One
  option: view prints a ready `edit FILE START END` line for the region. Another: auto-reindent a parse-failed
  line-range edit to the replaced lines' indentation.
