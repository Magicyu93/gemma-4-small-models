---
name: scripts
description: "The repro run, with run_skill_script: skill_name scripts + file_path scripts/repro.py, nothing else. Runs /tmp/repro.py on a clean copy of the original code and says REPRODUCED, NOT REPRODUCED or BROKEN. A call without skill_name is rejected."
---

# scripts

The planner's repro run. You do not need to load this skill first.

## repro.py: confirm the issue on the original code

Arguments, exactly two:
- skill_name: scripts
- file_path: scripts/repro.py

No positional_args, no args. A call without skill_name is rejected with INVALID_ARGUMENTS; send it again with both arguments. Never run it with run_command: it is not a file in /workspace. Never run /tmp/repro.py yourself with python3 either: run that way it imports the installed release of the package, not the code in /workspace.

It runs /tmp/repro.py on a clean copy of the original code, with the package imported from that copy:
- REPRODUCED: the script fails there, as it should. Check that the error is the one the issue describes.
- NOT REPRODUCED: it passes, so it does not show the issue.
- BROKEN: it fails because of a mistake in the script itself (SyntaxError, NameError).

It ends with a `NEXT:` line saying what to do.
