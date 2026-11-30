#!/usr/bin/env python3
"""Offline check of v19's `repro` command (no model): for every task whose statement has a runnable Python example
(scripts/eval/repro.py, ex_kind runnable), in the task's own agent container:
  1. run the submission's setup.py (installs the commands, runs the suite, prints the closing next-step line);
  2. `repro` with the statement's example on stdin (what `repro <<'EOF' ... EOF` does) on the unchanged code;
  3. apply the task's gold patch and run `repro` again (no arguments).
It prints what the agent would see at each step, the seconds, and whether /workspace changed.

Builds the inputs for scripts/local_env/run_folders.py --mode probe:
  <out>/patches/<task>.patch   adds .v19check/{example.b64,gold.b64} (the check moves them out of /workspace)
  <out>/check.py               the check, with the submission's setup.py and swe.py inside

usage: repro_check_build.py <submission skill scripts dir> <out dir>
then:  PROBE_PATCHES=<out>/patches PROBE_CHECK=<out>/check.py PROBE_OUT=<out>/out PROBE_HIDDEN=0 \
         .venv/bin/python scripts/local_env/run_folders.py --mode probe --submission <submission> \
         --results <out>/res --concurrency 4 --task-ids <ids> --timeout-seconds 240
"""
import base64
import json
import sys
import zlib
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import repro as R  # noqa: E402

src, out = Path(sys.argv[1]), Path(sys.argv[2])
(out / "patches").mkdir(parents=True, exist_ok=True)


def new_file(path, text):
    lines = text.splitlines()
    return ("diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n"
            % (path, path, path, len(lines)) + "".join("+" + l + "\n" for l in lines))


def b64(text):
    return base64.b64encode(text.encode()).decode()


ids = []
for line in open(P / "competition_data/tasks.jsonl"):
    task = json.loads(line)
    ex = R.example(task)
    if ex["kind"] != "runnable":
        continue
    gold = task["patch"] if task["patch"].endswith("\n") else task["patch"] + "\n"
    (out / "patches" / (task["instance_id"] + ".patch")).write_text(
        new_file(".v19check/example.b64", b64(ex["code"].rstrip("\n") + "\n"))
        + new_file(".v19check/gold.b64", b64(gold)))
    ids.append(task["instance_id"])

files = {n: base64.b64encode(zlib.compress((src / n).read_bytes())).decode() for n in ("setup.py", "swe.py")}
(out / "check.py").write_text('''import base64, os, shutil, subprocess, time, zlib
FILES = %r
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
def sh(cmd, timeout=200):
    t0 = time.time()
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, env=ENV, cwd="/workspace")
    return r.stdout + r.stderr, time.time() - t0
def status():
    return sh("git status --porcelain --untracked-files=all | grep -v adk_exec")[0].strip()
d = "/tmp/.v19skill/scripts"
os.makedirs(d, exist_ok=True)
for n, b in FILES.items():
    open(os.path.join(d, n), "wb").write(zlib.decompress(base64.b64decode(b)))
os.makedirs("/tmp/v19check", exist_ok=True)
for n in ("example", "gold"):
    open("/tmp/v19check/" + n, "wb").write(base64.b64decode(open("/workspace/.v19check/%%s.b64" %% n).read()))
shutil.rmtree("/workspace/.v19check")
print("WS_AT_START %%r" %% status())
o, s = sh("python3 -B %%s/setup.py" %% d)
print("==== SETUP %%.1fs, %%d chars; last lines:" %% (s, len(o)))
print("\\n".join(o.strip().splitlines()[-3:]))
o, s = sh("repro < /dev/null")
print("==== REPRO BEFORE ANY EXAMPLE %%.1fs" %% s); print(o)
o, s = sh("repro < /tmp/v19check/example")
print("==== REPRO EXAMPLE ON UNCHANGED CODE %%.1fs, %%d chars" %% (s, len(o))); print(o)
print("WS_AFTER_REPRO %%r" %% status())
o, s = sh("repro < /dev/null")
print("==== REPRO AGAIN, NO CHANGE %%.1fs, %%d chars" %% (s, len(o))); print(o)
o, s = sh("git apply --whitespace=nowarn /tmp/v19check/gold && echo GOLD_APPLIED")
print(o.strip())
o, s = sh("repro < /dev/null")
print("==== REPRO WITH THE GOLD PATCH %%.1fs, %%d chars" %% (s, len(o))); print(o)
o, s = sh("search zzzz_nothing_zzzz | tail -1")
print("==== FOOTER AFTER REPRO: " + o.strip())
''' % files)
print(" ".join(ids))
