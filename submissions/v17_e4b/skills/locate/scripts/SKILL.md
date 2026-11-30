---
name: scripts
description: "The locator's installer, run with run_skill_script: skill_name scripts + file_path scripts/install.py, nothing else. It copies /tmp/find.py and /tmp/show.py, which you then run with run_command. A call without skill_name is rejected."
---

# scripts

The locator's helper scripts. You do not need to load this skill first.

## install.py: run once, with run_skill_script

Arguments, exactly two:
- skill_name: scripts
- file_path: scripts/install.py

No positional_args, no args. A call without skill_name is rejected with INVALID_ARGUMENTS; send it again with both arguments.

It copies two helpers to /tmp. Run them with run_command, not with run_skill_script.

## /tmp/find.py: where to change the code

`python3 /tmp/find.py` followed by 2-8 names from the issue separated by spaces, most specific first. Each name is one word: a function, class, method, parameter, option, or a distinctive word of an error message. It ranks the Python source files of /workspace (tests excluded) and prints the 5 best, each with the line numbers of matching definitions and uses.

## /tmp/show.py: print several ranges in one call

`python3 /tmp/show.py` followed by up to 6 ranges separated by spaces, each the file path, a colon, the first line, a dash and the last line. Each range is printed under a `###` header with its line numbers, then the code itself without line numbers, so it can be copied exactly. At most 80 lines per range and 260 lines in all.
