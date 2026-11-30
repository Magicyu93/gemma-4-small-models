"""Copies this skill's helper scripts to /tmp so the locator can run them with run_command (v14; v15 also
copies rtrace.py to /tmp/trace.py, the planner's repro runner; suite.py installs it too).

Why: a skill call with a list argument (positional_args) lost skill_name in 32 of 54 calls in v11-v13 (the model
writes keys alphabetically and often closes the call after the list). This call takes no list, and afterwards
`python3 /tmp/find.py NAME ...` and `python3 /tmp/show.py FILE:A-B ...` need no skill arguments at all.
ADK runs a skill script from a temporary copy of the skill folder, so the helpers sit next to this file.
"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
done = []
for name, dest in (("find.py", "find.py"), ("show.py", "show.py"), ("rtrace.py", "trace.py")):
    src = os.path.join(HERE, name)
    if os.path.isfile(src):
        shutil.copyfile(src, os.path.join("/tmp", dest))
        if dest != "trace.py":           # v15: /tmp/trace.py is the planner's repro runner, not the locator's
            done.append("/tmp/" + dest)
if done:
    print("Installed " + " and ".join(done) + ".")
    print("NEXT: run_command `python3 /tmp/find.py` followed by 2-8 names from the issue separated by spaces. "
          "Later print code with `python3 /tmp/show.py` followed by ranges, each a file path, a colon, the first line, "
          "a dash and the last line.")
else:
    print("install failed: no helper scripts found next to install.py (%s)." % HERE)
