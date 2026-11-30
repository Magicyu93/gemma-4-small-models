"""v18 a2 setup: v18's setup.py without the suite run. Installs the agent's shell commands (swe.py) into
/usr/local/bin and records the start time (as in v16 A4).

Run once with run_skill_script (skill_name scripts, file_path scripts/setup.py, no other arguments: calls with a
list argument lost skill_name in 32/54 calls in v11-v13). ADK runs it from a temporary copy of the skill folder,
so swe.py sits next to this file. The sandbox runs as root; /usr/local/bin is first on PATH.
"""
import os
import shutil
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = "/usr/local/lib/swe"
STATE = "/tmp/swe"
COMMANDS = ["search", "view", "tests", "review", "pytest", "grep"]


def main():
    os.makedirs(LIB, exist_ok=True)
    os.makedirs(STATE, exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "swe.py"), os.path.join(LIB, "swe.py"))
    for c in COMMANDS:
        dest = os.path.join("/usr/local/bin", c)
        with open(dest, "w") as f:
            f.write('#!/bin/sh\nexec python3 -I -B %s/swe.py %s "$@"\n' % (LIB, c))
        os.chmod(dest, 0o755)
    if not os.path.exists(os.path.join(STATE, "start")):
        with open(os.path.join(STATE, "start"), "w") as f:
            f.write(str(time.time()))
    print("Installed shell commands for run_command: search, view, tests, review.")
    print("All installed.")


if __name__ == "__main__":
    main()
