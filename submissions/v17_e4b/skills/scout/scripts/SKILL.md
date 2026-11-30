---
name: scripts
description: "The test suite run, with run_skill_script: skill_name scripts + file_path scripts/suite.py, nothing else. Runs the whole existing test suite on the unchanged code the way the grader runs tests and lists the tests that already fail. A call without skill_name is rejected."
---

# scripts

The test scout's suite run. You do not need to load this skill first.

## suite.py: the whole existing test suite on the unchanged code

Arguments, exactly two:
- skill_name: scripts
- file_path: scripts/suite.py

No positional_args, no args. A call without skill_name is rejected with INVALID_ARGUMENTS; send it again with both arguments. Never run suite.py with run_command: it is not a file in /workspace.

It runs the whole existing tests/ folder on a clean copy of the code before any change, with the grader's pytest command, and lists the tests that already fail. These are environment failures: the hidden tests are not in the repository. The result is saved for the executor's check, so the check only runs the suite with the change. It ends with a `NEXT:` line.
