---
name: verify
description: The reviewer's check of the current /workspace changes, the first step of a review. Costs one tool call. Call run_skill_script with skill_name verify (the script's name) and file_path scripts/verify.py. No other arguments and no args field.
---

# verify

Call run_skill_script with skill_name verify, file_path scripts/verify.py and no other arguments. The skill_name is always the script's file name without .py, so for scripts/verify.py it is verify; a call without skill_name fails. You do not need to load this skill first.

The same checks as the coder's check (compile, import, scratch and test files, the whole existing test suite), plus the diff that will be graded and the coder's todo list (/tmp/todo.md, which it never changes). It ends with `VERIFY RESULT: PASS` or `FAIL` and a `NEXT:` line. There are at most 3 reviews: the 3rd says to submit whatever the result, and later runs answer SKIPPED.
