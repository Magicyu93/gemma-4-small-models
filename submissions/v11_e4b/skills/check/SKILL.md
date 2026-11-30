---
name: check
description: The coder's check of the current /workspace changes. Costs one tool call. Call run_skill_script with skill_name check (the script's name) and file_path scripts/check.py. No other arguments and no args field.
---

# check

Call run_skill_script with skill_name check, file_path scripts/check.py and no other arguments. The skill_name is always the script's file name without .py, so for scripts/check.py it is check; a call without skill_name fails. You do not need to load this skill first. check.py is not a file in /workspace: running it with run_command fails.

It finds the changed files itself, checks that the patch is not empty, no test or scratch files changed, every changed Python file compiles and imports, no diff markers were pasted into code, and the whole existing test suite still passes (only tests that fail with the change but not without it count). It ends with `CHECK RESULT: PASS` or `FAIL` and a `NEXT:` line. Run it as often as needed.
