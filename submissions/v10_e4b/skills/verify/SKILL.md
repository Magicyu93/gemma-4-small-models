---
name: verify
description: Checks the current /workspace changes. Costs one tool call. The coder runs it with run_skill_script, skill_name verify and file_path scripts/check.py; the reviewer uses file_path scripts/verify.py. No other arguments and no args field.
---

# verify

Two scripts, called with run_skill_script, skill_name verify and no other arguments. You do not need to load this skill first.

- file_path scripts/check.py: the coder's own check, as often as needed. It finds the changed files itself, checks that the patch is not empty, no test or scratch files changed, every changed Python file compiles and imports, no diff markers were pasted into code, and the closest existing tests still pass (failures that already existed before the change are ignored). It ends with `CHECK RESULT: PASS` or `FAIL` and a `NEXT:` line.
- file_path scripts/verify.py: the reviewer's check, the first step of a review. The same checks, plus the diff that will be graded and the coder's todo list (/tmp/todo.md, which it never changes). It ends with `VERIFY RESULT: PASS` or `FAIL` and a `NEXT:` line. There are at most 3 reviews: the 3rd says to submit whatever the result, and later runs answer SKIPPED.
