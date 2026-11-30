"""v16 setup: installs the agent's shell commands (swe.py) into /usr/local/bin and records the start time.

Run once with run_skill_script (skill_name scripts, file_path scripts/setup.py, no other arguments: calls with a
list argument lost skill_name in 32/54 calls in v11-v13). ADK runs it from a temporary copy of the skill folder,
so swe.py sits next to this file. The sandbox runs as root; /usr/local/bin is first on PATH.
CONFIG: the commands to install, the time budget the stage line counts against, and the mode (fix | probe).
"""
import json
import os
import shutil
import time

CONFIG = {"minutes": 8, "mode": "fix", "commands": ["search", "view", "edit", "insert", "undo", "tests", "review", "pytest", "grep"]}
HELP = {"search": "search WORDS: best source files and functions for words from the issue.",
        "view": "view FILE START END: those lines with line numbers (not part of the code).",   # A4 text, kept
        "edit": "edit FILE START END <<'EOF' (new lines, then EOF): replaces lines START-END. insert FILE LINE <<'EOF': adds lines before LINE. undo FILE: reverts the last edit.",
        "tests": "tests: related existing tests, new failures marked. review: your patch with red flags.",
        "probe": "probe: runs /tmp/probe.py on the original code (and on your changed code once you edit) and compares."}

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = "/usr/local/lib/swe"
os.makedirs(LIB, exist_ok=True)
os.makedirs("/tmp/swe", exist_ok=True)
shutil.copyfile(os.path.join(HERE, "swe.py"), os.path.join(LIB, "swe.py"))
with open(os.path.join(LIB, "config.json"), "w") as f:
    json.dump(CONFIG, f)
for c in CONFIG["commands"]:
    dest = os.path.join("/usr/local/bin", c)
    with open(dest, "w") as f:
        f.write('#!/bin/sh\nexec python3 -I -B %s/swe.py %s "$@"\n' % (LIB, c))
    os.chmod(dest, 0o755)
if not os.path.exists("/tmp/swe/start"):
    with open("/tmp/swe/start", "w") as f:
        f.write(str(time.time()))
shown = [c for c in CONFIG["commands"] if c in HELP]
print("Installed shell commands for run_command: " + ", ".join(c for c in CONFIG["commands"] if c != "grep") + ".")
for c in shown:
    print(HELP[c])
