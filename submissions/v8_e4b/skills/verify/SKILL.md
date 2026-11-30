---
name: verify
description: The reviewer's check of the current /workspace changes. Costs one tool call. Run it with run_skill_script(skill_name="verify", file_path="scripts/verify.py") and no other arguments.
---

# verify

Run `run_skill_script(skill_name="verify", file_path="scripts/verify.py")` as the first step of a review. You do not need to load this skill first.

It first reads the coder's todo list in /tmp/todo.md (it never changes it). If the list is missing or has an open item, it answers `VERIFY RESULT: REFUSED` at once and runs nothing else; a refusal does not count as a review.

Otherwise it prints the diff that will be graded and checks that the patch is not empty, no test or scratch files changed, every changed Python file compiles and imports, no diff markers were pasted into code, and the closest existing tests still pass (failures that already existed before the change are ignored). It ends with `VERIFY RESULT: PASS` or `FAIL` and a `NEXT:` line. There are at most 3 reviews: the 3rd says to submit whatever the result, and later runs answer SKIPPED.
