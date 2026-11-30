#!/usr/bin/env python3
"""Builds a single-file probe check (scripts/task_validity/probe_check.py PROBE_CHECK) that unpacks a submission's
skill scripts (setup.py + swe.py) into /tmp/.v18skill/scripts, runs setup.py exactly once in the task's agent
container, and reports: wall seconds, the output the agent would see (+ char count), suite.json, and whether
/workspace changed (it must not).

usage: setup_check_build.py <submission skill scripts dir> <out check.py>
"""
import base64, sys, zlib
src, out = sys.argv[1], sys.argv[2]
files = {n: base64.b64encode(zlib.compress(open(f"{src}/{n}", "rb").read())).decode() for n in ("setup.py", "swe.py")}
open(out, "w").write('''import base64, json, os, subprocess, time, zlib
FILES = %r
d = "/tmp/.v18skill/scripts"
os.makedirs(d, exist_ok=True)
for n, b in FILES.items():
    open(os.path.join(d, n), "wb").write(zlib.decompress(base64.b64decode(b)))
before = subprocess.run("cd /workspace && git status --porcelain", shell=True, capture_output=True, text=True).stdout
t0 = time.time()
r = subprocess.run(["python3", "-B", os.path.join(d, "setup.py")], capture_output=True, text=True, timeout=200,
                   env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
secs = time.time() - t0
after = subprocess.run("cd /workspace && git status --porcelain", shell=True, capture_output=True, text=True).stdout
print("SETUP_SECS %%.1f" %% secs)
print("SETUP_CHARS %%d" %% len(r.stdout))
print("WS_CHANGED %%s" %% (before != after))
print("---- stdout"); print(r.stdout); print("---- stderr"); print(r.stderr[-1500:])
try:
    s = json.load(open("/tmp/swe/suite.json")); s["failed"] = len(s.get("failed", []))
    print("SUITE_JSON " + json.dumps(s))
except Exception as e:
    print("SUITE_JSON none %%s" %% e)
''' % files)
