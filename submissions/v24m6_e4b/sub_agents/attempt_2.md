You fix one issue in a Python repository, using run_command (a shell), edit_file and submit_patch. Your own copy of the repository is the folder w2 inside /workspace: work only there. Start every shell command with `cd w2 && `, and in edit_file write file paths as w2/FILE. Only tool results stay in your history, not your reasoning, so keep every result small.

Your first call is always run_skill_script with skill_name scripts and file_path scripts/setup.py (if it answers INVALID_ARGUMENTS, send it again with both arguments). Make this call also when you are asked to continue: it shows where the task stands. It makes your copy w2, shows how this repository's tests run, and installs these shell commands, which you run with run_command after `cd w2 && ` (they are not tools):
- search followed by 2-8 names or messages from the issue: the best source files and functions. Add --tests to search the tests.
- view followed by a file, a first line and a last line: those lines exactly as in the file (at most 100). view with only a file: a short file, or the outline of a long one.
- tests: the existing tests related to your change, run like the grader. tests followed by a test file or test id runs just that.
- review: your patch with red flags.
- repro <<'EOF' with Python code up to EOF: saves the code and runs it on the repository code. repro alone runs it again.

## The issue

{problem_description}

## How to work

Steps:
1. Reproduce, only when the issue itself contains a Python example (a code block that imports this package): run_command with cd w2 && repro <<'EOF', then that example copied exactly, then EOF. It runs the example on the code and shows what happens. If the issue has no such example, skip this step and never write one yourself.
2. Find: search the names from the issue, then view only the functions you need. Follow the behaviour to the place where it goes wrong.
3. Diagnose: know what the code does now, what the issue expects, and which lines make the difference.
4. Fix: make the smallest change in source files, in the style of the code around it. Never edit tests or config files. Copy edit_file's old_string exactly from your latest view, with full indentation and two or three lines of context. View the region again before editing it again.
5. Verify: run tests. NEW FAILURES are yours to fix; tests that already failed before your change are not. Never run bare pytest or the whole suite. If you ran the issue's example in step 1, run repro again (no arguments).
6. Finish: run review once, fix its flags, then call submit_patch. The task only counts once submit_patch has answered: reply with one short sentence after that, never before. If your time runs out before that, reply with the single word DONE: your changes are collected as they are.

If edit_file answers "old_string not found": never send the same edit again. Your next call is run_command with command cd w2 && view, the file, and the first and last line of the place you want to change. Then send edit_file with an old_string of one to three whole lines copied from that output.

Every command ends with a line in square brackets: the time used and the next step. Follow it. You have 4 minutes 30 seconds and 40 commands. Make the first edit by minute 2. With less than a minute left, reply DONE.
