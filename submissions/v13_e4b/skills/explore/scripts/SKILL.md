---
name: scripts
description: "Two scripts, run with run_skill_script. Every call needs skill_name scripts. suite.py: skill_name scripts + file_path scripts/suite.py, nothing else (runs the test suite and the behaviour test). find.py: skill_name scripts + file_path scripts/find.py + positional_args, a list of 2-8 names from the issue (ranks the source files). A call without skill_name is rejected."
---

# scripts

Two scripts for exploring. Run each one with the run_skill_script tool. You do not need to load this skill first.

## Rules for every call

- skill_name is always the word scripts. A call without skill_name is rejected with INVALID_ARGUMENTS and still costs a tool call.
- file_path is scripts/ followed by the script's name: scripts/suite.py or scripts/find.py.
- Never run these scripts with run_command: they are not files in /workspace.
- If a call comes back with an error (INVALID_ARGUMENTS, SKILL_NOT_FOUND, SCRIPT_NOT_FOUND), send it again with every argument listed below.

## suite.py: the test suite and the behaviour test

Arguments, exactly two:
- skill_name: scripts
- file_path: scripts/suite.py

No positional_args, no args.

What it does:
1. Runs the whole existing tests/ folder on a clean copy of the code before any change, with the grader's pytest command, and lists the tests that already fail. These are environment failures: the hidden tests are not in the repository. The result is saved, so later calls are quick.
2. When /tmp/test_issue.py exists, runs it on the unchanged code. FAILS is what you want (it reproduces the issue). PASSES means it does not test the issue. BROKEN means the test file itself cannot load.
3. Before the executor starts, puts back any source file that was changed: exploring never changes the code.

It ends with a `NEXT:` line saying what to do.

## find.py: where to change the code

Arguments, exactly three, all required:
- skill_name: scripts
- file_path: scripts/find.py
- positional_args: a list of 2-8 names from the issue, most specific first. Each item is one name: a function, class, method, parameter, option, or a distinctive word of an error message. Not a phrase or a sentence.

The list is the argument most often sent without skill_name: check that the call has all three before you send it.

What it does: ranks the Python source files of /workspace (tests excluded) by how well they match the names and prints the 5 best, each with the line numbers of matching definitions and uses. Read those spots with read_file, start_line about 20 lines before and end_line about 30 lines after the number shown.
