---
name: find
description: Finds where to change the code. Costs one tool call. Call run_skill_script with skill_name find (the script's name), file_path scripts/find.py, and positional_args a list of 2-8 names from the issue. It prints the most likely source files with line numbers.
---

# find

Call run_skill_script with three arguments: skill_name find, file_path scripts/find.py, and positional_args: a list of 2-8 names from the issue (functions, classes, methods, parameters, options, error-message words). The skill_name is always the script's file name without .py, so for scripts/find.py it is find; a call without skill_name fails. You do not need to load this skill first.

It ranks the Python source files of /workspace (tests excluded) by how well they match the names and prints the 5 best, each with the line numbers of matching definitions and uses. Read those spots with read_file, start_line about 20 lines before and end_line about 30 after the number shown.
