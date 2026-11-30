"""v16 setup: installs the agent's shell commands (swe.py) into /usr/local/bin and records the start time.

Run once with run_skill_script (skill_name scripts, file_path scripts/setup.py, no other arguments: calls with a
list argument lost skill_name in 32/54 calls in v11-v13). ADK runs it from a temporary copy of the skill folder,
so swe.py sits next to this file. The sandbox runs as root; /usr/local/bin is first on PATH.
"""
import os
import shutil
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = "/usr/local/lib/swe"
COMMANDS = ["search", "view", "edit", "insert", "undo", "tests", "review"]
os.makedirs(LIB, exist_ok=True)
os.makedirs("/tmp/swe", exist_ok=True)
shutil.copyfile(os.path.join(HERE, "swe.py"), os.path.join(LIB, "swe.py"))
for c in COMMANDS:
    dest = os.path.join("/usr/local/bin", c)
    with open(dest, "w") as f:
        f.write('#!/bin/sh\nexec python3 -I -B %s/swe.py %s "$@"\n' % (LIB, c))
    os.chmod(dest, 0o755)
if not os.path.exists("/tmp/swe/start"):
    with open("/tmp/swe/start", "w") as f:
        f.write(str(time.time()))
print("Installed shell commands for run_command: " + ", ".join(COMMANDS) + ".")
print("search WORDS: best source files and functions for words from the issue.")
print("view FILE START END: numbered lines. edit FILE START END with a heredoc: replace those lines.")
print("tests: related existing tests, new failures marked. review: your patch with red flags.")
