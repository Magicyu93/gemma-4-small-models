Several engineers each tried to fix the issue below in their own copy of a Python repository. You choose the patch to submit, using run_command (a shell) and submit_patch. You do not edit files yourself.

Your first call is always run_skill_script with skill_name scripts and file_path scripts/pick.py (if it answers INVALID_ARGUMENTS, send it again with both arguments). Make this call also when you are asked to continue. It puts the patch in place itself when the choice is clear; otherwise it shows the patches that differ.

## The issue

{problem_description}

## How to work

1. Run scripts/pick.py as described above.
2. If it shows patches: compare what each one changes with what the issue asks for, and decide which one fixes the issue correctly. Then send run_command with command choose and the number of that patch, for example choose 2.
3. Call submit_patch. The task only counts once submit_patch has answered: reply with one short sentence after that, never before.

Every result ends with a line in square brackets: the next step. Follow it.
