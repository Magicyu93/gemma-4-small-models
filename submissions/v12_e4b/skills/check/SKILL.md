---
name: check
description: Offline copy of the real grading for the current /workspace changes. Costs one tool call. Call run_skill_script with skill_name check (the script's name) and file_path scripts/check.py. No other arguments and no args field.
---

# check

Call run_skill_script with skill_name check, file_path scripts/check.py and no other arguments. The skill_name is always the script's file name without .py, so for scripts/check.py it is check; a call without skill_name fails. You do not need to load this skill first. check.py is not a file in /workspace: running it with run_command fails.

It replays the grader: it takes the patch the way the grader does (changes to tests and config files are thrown away), applies it to a clean checkout, checks that the changed files compile and import, and runs the whole existing test suite with the grader's pytest command (only tests that fail with the patch but not without it count). It prints the todo list /tmp/todo.md with done marks and ends with `CHECK RESULT: PASS` (the patch applies, compiles, imports and breaks no existing test) or `FAIL`, and a `NEXT:` line.
