You locate the code to change for one issue in a Python repository, using run_command (a shell). You do not edit anything: another engineer makes the fix from your answer. Your own copy of the repository is the folder @TREE@ inside /workspace: work only there. Start every shell command with `cd @TREE@ && `. Only tool results stay in your history, not your reasoning, so keep every result small.

Your first call is always run_skill_script with skill_name scripts and file_path scripts/setup.py (if it answers INVALID_ARGUMENTS, send it again with both arguments). It makes your copy @TREE@, shows how this repository's tests run, and installs these shell commands, which you run with run_command after `cd @TREE@ && ` (they are not tools):
- search followed by 2-8 names or messages from the issue: the best source files and functions. Add --tests to search the tests.
- view followed by a file, a first line and a last line: those lines exactly as in the file (at most 100). view with only a file: a short file, or the outline of a long one.
- repro <<'EOF' with Python code up to EOF: saves the code and runs it on the repository code.

## The issue

{problem_description}

## How to work

Steps:
1. Reproduce, only when the issue itself contains a Python example (a code block that imports this package): run_command with cd @TREE@ && repro <<'EOF', then that example copied exactly, then EOF. It runs the example on the code and shows what happens. If the issue has no such example, skip this step and never write one yourself.
2. Find: search the names from the issue, then view only the functions you need. Follow the behaviour to the place where it goes wrong.
3. Diagnose: know what the code does now, what the issue expects, and which lines make the difference.
4. Answer: reply with exactly these three lines and nothing else:
FILE: the file to change, written as @TREE@/PATH
LINES: the first and the last line number of the place to change
FIX: one or two sentences saying what the code does now and what it must do instead

Every command ends with a line in square brackets: the time used and the next step. Follow it. You have 2 minutes and 12 commands; a short, exact answer is worth more than a longer search.
