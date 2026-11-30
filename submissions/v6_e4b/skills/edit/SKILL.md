---
name: edit
description: 'Replaces lines in a /workspace file. Costs one tool call. Call run_skill_script(skill_name="edit", file_path="scripts/edit.py", args={"file": "pkg/mod.py", "old": "<lines now in the file>", "new": "<replacement lines>"}).'
---

# edit

Call `run_skill_script(skill_name="edit", file_path="scripts/edit.py", args={"file": "pkg/mod.py", "old": "...", "new": "..."})`. You do not need to load this skill first.

- `old`: 2-5 whole lines that are in the file now. Small whitespace or escaping slips are tolerated.
- `new`: the lines that replace them.
- `EDIT APPLIED` prints the changed lines with their line numbers: that is the file now.
- `EDIT ALREADY APPLIED`: the file already has the change. Move on.
- `EDIT NOT APPLIED` says why and prints the closest lines in the file now. Copy `old` from them, without the `N| ` prefix.
- An edit that would leave a Python file unable to compile is refused and the file is unchanged.
