"""PROBE_CHECK script for probe_check.py (runs inside the agent container). /workspace = original code + gold patch
+ .repro_probe/{repro.py,todo.md,trace.py}. Prints the planner-facing trace report (original code, gold targets)
and one JSON line per copy (BASE = original, GOLD = with the gold patch)."""
import importlib.util, json, os, shutil, subprocess
os.chdir("/workspace")
if not os.path.isfile(".repro_probe/repro.py"):
    print("NO_REPRO"); raise SystemExit
for n in ("repro.py", "todo.md", "trace.py"):
    shutil.copy(".repro_probe/" + n, "/tmp/" + n)
open("/tmp/.swe_check_ran", "w").write("probe")          # stops trace.py from reverting the gold edits
spec = importlib.util.spec_from_file_location("rtrace", "/tmp/trace.py")
rt = importlib.util.module_from_spec(spec); spec.loader.exec_module(rt)
print(subprocess.run("python3 /tmp/trace.py", shell=True, capture_output=True, text=True, timeout=120).stdout)
targets = rt.read_targets()
rt.fresh_base()
for name, copy in (("BASE", rt.BASE), ("GOLD", "/workspace")):
    r = rt.run(copy)
    rows = rt.reach(r, targets, copy=rt.BASE)
    files = {t[1] for t in targets}
    print("JSON " + json.dumps({"copy": name, "verdict": rt.classify(r), "rc": r["rc"], "sig": rt.exc_signature(r),
                                "exc": r["exc"], "out": rt.normalize(r["stdout"], copy)[-2000:],
                                "reach_fn": rt.reached(rows), "reach_file": any(c[0] in files for c in r["calls"]),
                                "ncalls": len(r["calls"]), "reach": [x[2] for x in rows]}))
    if name == "BASE":
        subprocess.run("git checkout -q -f HEAD -- . && git clean -fdq", shell=True, cwd=rt.BASE)
subprocess.run("git worktree remove --force /tmp/.swe_base; git worktree prune; rm -f /tmp/.swe_check_ran", shell=True)
