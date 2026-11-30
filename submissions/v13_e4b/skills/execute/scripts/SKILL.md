---
name: scripts
description: "The check, run with run_skill_script: skill_name scripts + file_path scripts/check.py, nothing else. An offline copy of the real grading for the current /workspace changes, ending in CHECK RESULT: PASS or FAIL. A call without skill_name is rejected."
---

# scripts

The executor's check. Run it with the run_skill_script tool. You do not need to load this skill first.

## Rules for every call

- skill_name is always the word scripts. A call without skill_name is rejected with INVALID_ARGUMENTS and still costs a tool call.
- Never run check.py with run_command: it is not a file in /workspace.
- If a call comes back with an error (INVALID_ARGUMENTS, SKILL_NOT_FOUND, SCRIPT_NOT_FOUND), send it again with both arguments below.

## check.py: an offline copy of the real grading

Arguments, exactly two:
- skill_name: scripts
- file_path: scripts/check.py

No positional_args, no args.

What it does:
1. Takes the patch the way the grader does: changes to tests and config files are thrown away.
2. Applies it to a clean checkout and checks that every changed file compiles and imports.
3. Runs the behaviour test /tmp/test_issue.py, written by the explorer, with the grader's pytest command in place of the hidden tests: without the patch it must FAIL, with the patch it must PASS.
4. Runs the whole existing test suite with the patch. Only tests that fail with the patch but pass without it count.
5. Marks each item of the todo list /tmp/todo.md done `[x]` or open `[ ]` from the diff.

It prints the todo list, the BEHAVIOUR TEST result without and with the patch, then `CHECK RESULT: PASS` or `CHECK RESULT: FAIL` with each PROBLEM, and a `NEXT:` line saying what to do.
