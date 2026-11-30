---
name: verify
description: Checks the current /workspace changes before submit_patch. Costs one tool call. Run it with run_skill_script(skill_name="verify", file_path="scripts/verify.py") and no other arguments.
---

# verify

Run `run_skill_script(skill_name="verify", file_path="scripts/verify.py")` after your edit and before `submit_patch`. You do not need to load this skill first.

It checks that the patch is not empty, that no test or scratch files changed, that every changed Python file compiles and imports, that no diff markers were pasted into code, and that the closest existing tests still pass. Test failures that already existed before your change are ignored.

The output ends with `VERIFY RESULT: PASS`, `FAIL` or `SKIPPED`, followed by a `NEXT:` line. Do what the `NEXT:` line says. You get at most 3 verifications; after that it answers SKIPPED and you must call `submit_patch`.
