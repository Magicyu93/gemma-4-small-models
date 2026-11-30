#!/usr/bin/env python3
"""Container check of v24 without the model: both setups at once, commands inside a copy, an edit sent to the wrong
folder, the patch kept in /workspace, pick and choose. Builds <out>/check.py and empty <out>/patches/<task>.patch.

usage: check_build.py <submission> <out dir> <task id> ...
then:  PROBE_PATCHES=<out>/patches PROBE_CHECK=<out>/check.py PROBE_OUT=<out>/out PROBE_HIDDEN=0 \
         .venv/bin/python scripts/local_env/run_folders.py --mode probe --submission <submission> \
         --results <out>/res --concurrency 3 --task-ids <ids> --timeout-seconds 240
"""
import base64
import sys
import zlib
from pathlib import Path

sub, out, ids = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
(out / "patches").mkdir(parents=True, exist_ok=True)
for t in ids:
    (out / "patches" / (t + ".patch")).write_text("")
KS = sorted(p.name[1:] for p in (sub / "skills").glob("t[0-9]"))
files = {"swe.py": sub / "skills/t1/scripts/scripts/swe.py", "pick.py": sub / "skills/pick/scripts/scripts/pick.py"}
files.update({"setup%s.py" % k: sub / ("skills/t%s/scripts/scripts/setup.py" % k) for k in KS})
enc = {n: base64.b64encode(zlib.compress(p.read_bytes())).decode() for n, p in files.items()}
(out / "check.py").write_text('''import base64, os, subprocess, time, zlib, json, glob
FILES = %r
KS = %r
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
def sh(cmd, cwd="/workspace"):
    t0 = time.time()
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=200, env=ENV, cwd=cwd)
    return (r.stdout + r.stderr).strip(), time.time() - t0
def show(title, cmd, n=4):
    o, secs = sh(cmd); lines = o.split("\\n")
    print("---- %%s (%%.1fs)   $ %%s" %% (title, secs, cmd)); print("\\n".join(l[:260] for l in (lines[:n-2] + ["  ..."] + lines[-2:] if len(lines) > n else lines)))
    return o
for k in KS:
    d = "/tmp/.vskill%%s/scripts" %% k
    os.makedirs(d, exist_ok=True)
    open(d + "/setup.py", "wb").write(zlib.decompress(base64.b64decode(FILES["setup%%s.py" %% k])))
    open(d + "/swe.py", "wb").write(zlib.decompress(base64.b64decode(FILES["swe.py"])))
d = "/tmp/.vskillp/scripts"; os.makedirs(d, exist_ok=True)
open(d + "/pick.py", "wb").write(zlib.decompress(base64.b64decode(FILES["pick.py"])))
open(d + "/swe.py", "wb").write(zlib.decompress(base64.b64decode(FILES["swe.py"])))
print(sh("du -sh /workspace /workspace/.git | tr '\\\\n' ' '; git status --short | wc -l")[0])
t0 = time.time()
ps = [subprocess.Popen("python3 -B /tmp/.vskill%%s/scripts/setup.py" %% k, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd="/workspace", env=ENV) for k in KS]
outs = [p.communicate()[0] for p in ps]
print("---- both setups at once: %%.1fs" %% (time.time() - t0))
for o in outs:
    print("\\n".join(l[:260] for l in o.strip().split("\\n")[-4:])); print("  ==")
print(sh("du -sh /workspace/w1 | tr '\\\\n' ' '; cat .git/info/exclude | tail -3 | tr '\\\\n' ' '; git status --short | head -5")[0])
F = sh("git ls-files '*.py' | /usr/bin/grep -v test | xargs wc -l | sort -n | tail -2 | head -1 | awk '{print $2}'")[0]
print("FILE", F)
show("no cd", "view %%s 1 5" %% F, 3)
show("search in w1", "cd w1 && search %%s" %% os.path.basename(F)[:-3], 6)
show("view with prefix", "cd w1 && view w1/%%s 1 6" %% F, 9)
show("outline", "cd w2 && view %%s" %% F, 4)
show("grep", "cd w1 && grep -n 'import' %%s | head -3" %% F, 4)
show("tests before a change", "cd w1 && tests", 3)
sh("echo '# attempt one' >> w1/%%s" %% F)
show("tests w1", "cd w1 && tests", 6)
show("review w1", "cd w1 && review", 12)
show("after review w1", "cd w1 && view %%s 1 3" %% F, 3)
print("root after w1's review:", open("/tmp/swe/root.json").read()[:120], "|", sh("git diff --stat | tail -1")[0] or "(clean)")
sh("echo '# stray two' >> %%s" %% F)       # attempt 2 edits without its folder (it viewed the file last)
show("w2 after a stray edit", "cd w2 && view w2/%%s 1 3" %% F, 6)
print("w2 diff:", sh("git diff --stat | tail -1", cwd="/workspace/w2")[0], "| root:", sh("git diff | /usr/bin/grep '^+#'")[0] or "(clean)")
show("resume w2", "cd w2 && SWE_TREE=w2 python3 -I -B /usr/local/lib/swe/swe.py resume", 8)
# move the clock: 5 minutes in
start = float(open("/tmp/swe/start").read()); open("/tmp/swe/start", "w").write(str(start - 300))
show("w2 late command", "cd w2 && view w2/%%s 10 12" %% F, 4)
print("root holds:", open("/tmp/swe/root.json").read()[:200], "| root diff:", sh("git diff --stat | tail -1")[0])
open("/tmp/swe/start", "w").write(str(start - 350))
show("w2 after its time", "cd w2 && view w2/%%s 20 22" %% F, 4)
show("pick", "python3 -B /tmp/.vskillp/scripts/pick.py", 40)
show("choose", "choose 2", 4)
print("root diff:", sh("git add -N . && git diff --stat _swegemma_baseline | tail -3")[0])
show("pick again", "python3 -B /tmp/.vskillp/scripts/pick.py", 4)
print("strays:", sh("ls /tmp/swe/strays 2>/dev/null | wc -l")[0], "| picked:", open("/tmp/swe/picked").read())
sh("git checkout -q -- . ; rm -rf w1 w2")
''' % (enc, KS))
print("wrote", out / "check.py")
