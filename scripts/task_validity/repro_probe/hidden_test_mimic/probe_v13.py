"""PROBE_CHECK: run .repro_probe/test_{exp,fin}.py as tests/test_swe_issue.py on the original code (BASE) and on /workspace (gold applied)."""
import json, os, re, shutil, subprocess
WS, BASE = "/workspace", "/tmp/.swe_base"
FLAGS = ("-q -rA --tb=short --import-mode=prepend -p no:cacheprovider -p no:anyio -o timeout=0 "
         "-o norecursedirs='.* build dist venv' -o python_classes='Test* *Test'")
def sh(cmd, cwd, env=None, timeout=60):
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"
sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune; git worktree add --detach %s HEAD -q" % (BASE, BASE, BASE), WS)
for name in ("exp", "fin"):
    src = os.path.join(WS, ".repro_probe/test_%s.py" % name)
    if not os.path.isfile(src):
        continue
    for label, copy in (("BASE", BASE), ("GOLD", WS)):
        dest = "tests/test_swe_issue.py" if os.path.isdir(os.path.join(copy, "tests")) else "test_swe_issue.py"
        shutil.copyfile(src, os.path.join(copy, dest))
        env = dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")
        rc, out = sh("timeout 45 python3 -s -m pytest %s %s" % (dest, FLAGS), copy, env)
        os.remove(os.path.join(copy, dest))
        tests = {}
        for m in re.finditer(r"(?m)^(PASSED|FAILED|ERROR) (\S+)", out):
            tests[m.group(2).split("::", 1)[-1]] = m.group(1)
        errs = [l.strip()[:300] for l in out.splitlines() if l.startswith("E ")][:8]
        last = [l for l in out.strip().splitlines() if l.strip()][-1:] or [""]
        print("JSON " + json.dumps({"file": name, "copy": label, "rc": rc, "tests": tests, "errs": errs, "last": last[0][:200],
                                    "tail": out[-1500:]}))
sh("git worktree remove --force %s; git worktree prune" % BASE, WS)
