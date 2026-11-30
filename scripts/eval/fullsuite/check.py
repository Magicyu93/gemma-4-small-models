"""Runs inside the task's agent container (scripts/task_validity/probe_check.py, PROBE_CHECK): the repo's whole
existing test suite on /workspace = base code + the patch under test. No hidden tests (PROBE_HIDDEN=0).

Prints one line: FULLSUITE <base64(zlib(json))> with
  {"rc": pytest exit code (124 = cut at SUITE_SECS), "secs", "roots", "passed": [ids], "failed": [ids of FAILED and
   ERROR tests, a file path for a collection error], "summary": pytest's last line}
The flags are the grader's (as in the v15 check.py), plus -v so outcomes are printed test by test and survive a
timeout, and a per-test timeout so tests that wait for the network can't use up the budget.
"""
import base64
import json
import os
import re
import subprocess
import time
import zlib

WS = "/workspace"
SUITE_SECS = 195
FLAGS = ("-v -rfE --tb=no --import-mode=prepend -p no:cacheprovider -p no:anyio -o timeout=20 "
         "-o norecursedirs='.* build dist venv' -o python_classes='Test* *Test' "
         "--continue-on-collection-errors -p no:randomly")
OUTCOME = re.compile(r"^(.+?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)(\s+\[\s*\d+%\])?\s*$")

roots = [d for d in ("tests", "test", "testing") if os.path.isdir(os.path.join(WS, d))][:1]
env = dict(os.environ, PYTHONPATH=WS, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")
t0 = time.time()
cmd = "timeout %d python3 -s -m pytest %s %s" % (SUITE_SECS, " ".join(roots), FLAGS)
r = subprocess.run(cmd, shell=True, cwd=WS, capture_output=True, text=True, env=env)
passed, failed = set(), set()
for line in r.stdout.splitlines():
    m = OUTCOME.match(line)
    if m and "::" in m.group(1):
        (passed if m.group(2) in ("PASSED", "XPASS") else failed if m.group(2) in ("FAILED", "ERROR") else set()
         ).add(m.group(1).strip())
    elif line.startswith(("FAILED ", "ERROR ")):          # short summary: also holds collection errors
        failed.add(line.split(" ", 1)[1].split(" - ", 1)[0].strip())
passed -= failed
lines = [l for l in r.stdout.strip().splitlines() if l.strip()]
res = {"rc": r.returncode, "secs": round(time.time() - t0, 1), "roots": roots, "passed": sorted(passed),
       "failed": sorted(failed), "summary": (lines[-1] if lines else r.stderr.strip()[-300:])[:300]}
print("FULLSUITE " + base64.b64encode(zlib.compress(json.dumps(res).encode(), 9)).decode())
