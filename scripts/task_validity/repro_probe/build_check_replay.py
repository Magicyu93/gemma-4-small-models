"""M1 check replay inputs (docs/v15_plan.md). usage: build_check_replay.py <results dir> <gold|agent> <out dir>
       [--checks <old check.py> <new check.py> <rtrace.py>]
Writes <out>/<task>.patch for all 129 tasks = (gold patch | the run's patches/<task>.patch) + .repro_probe/{repro.py,
todo.md} rebuilt from the run's trace, and <out>/_wrapper.py: the PROBE_CHECK script that moves .repro_probe to /tmp
and runs the old check, then the new check, in the same container (outputs separated by '#### OLD' / '#### NEW')."""
import glob, json, os, re, sys
P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
res, mode, out = sys.argv[1:4]
old, new, rtr = (sys.argv[sys.argv.index("--checks") + 1: sys.argv.index("--checks") + 4] if "--checks" in sys.argv else
                 (P + "/submissions/v14_e4b/skills/execute/scripts/scripts/check.py",
                  P + "/submissions/v15_e4b/skills/execute/scripts/scripts/check.py",
                  P + "/submissions/v15_e4b/skills/execute/scripts/scripts/rtrace.py"))
os.makedirs(out, exist_ok=True)
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P + "/competition_data/tasks.jsonl")}
HD = lambda name: re.compile(r"cat\s*>\s*/tmp/%s\s*<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\1[ \t]*(?:\n|$)" % re.escape(name), re.S)
def final(tf, name):
    cur, rx = None, HD(name)
    for s in json.load(open(tf))["steps"]:
        for tc in s.get("tool_calls") or []:
            a = tc.get("arguments") or {}
            if tc["function_name"] == "run_command":
                c = str(a.get("command", ""))
                for m in rx.finditer(c):
                    cur = m.group(2) + "\n"
                if name == "todo.md":   # appends by the executor
                    for m in re.finditer(r"cat\s*>>\s*/tmp/todo\.md\s*<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\1", c, re.S):
                        cur = (cur or "") + m.group(2) + "\n"
            elif tc["function_name"] == "edit_file" and (a.get("filepath") or a.get("file_path")) == "/tmp/" + name:
                o, n = a.get("old_string", ""), a.get("new_string", "")
                if cur is not None and o and cur.count(o) == 1:
                    cur = cur.replace(o, n)
    return cur
def new_file(path, text):
    lines = text.splitlines()
    return ("diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n" % (path, path, path, len(lines))
            + "".join("+" + l + "\n" for l in lines))
traces = {f.split("trace_")[-1][:-5]: f for f in glob.glob(res + "/groups/*/traces/trace_*.json")}
n = 0
for t, task in tasks.items():
    if mode == "gold":
        base = task["patch"]
    else:
        pf = os.path.join(res, "patches", t + ".patch")
        base = open(pf).read() if os.path.exists(pf) else ""
    if base and not base.endswith("\n"):
        base += "\n"
    extra = ""
    if t in traces:
        for name in ("repro.py", "todo.md"):
            c = final(traces[t], name)
            if c:
                extra += new_file(".repro_probe/" + name, c)
    extra += (new_file(".repro_probe/old_check.py", open(old).read()) + new_file(".repro_probe/new_check.py", open(new).read())
              + new_file(".repro_probe/rtrace.py", open(rtr).read()))
    open(os.path.join(out, t + ".patch"), "w").write(base + extra)
    n += 1
open(os.path.join(out, "_wrapper.py"), "w").write('''import os, shutil, subprocess
os.chdir("/workspace")
d = "/tmp/.replay"
os.makedirs(d + "/old", exist_ok=True); os.makedirs(d + "/new", exist_ok=True)
for n in ("repro.py", "todo.md"):
    if os.path.isfile(".repro_probe/" + n):
        shutil.copy(".repro_probe/" + n, "/tmp/" + n)
shutil.copy(".repro_probe/old_check.py", d + "/old/check.py")
shutil.copy(".repro_probe/new_check.py", d + "/new/check.py")
shutil.copy(".repro_probe/rtrace.py", d + "/new/rtrace.py")
shutil.rmtree(".repro_probe", ignore_errors=True)
for tag in ("old", "new"):
    for f in ("/tmp/.swe_check_ran", "/tmp/.swe_suite_base.json"):
        if os.path.exists(f): os.remove(f)
    print("#### " + tag.upper(), flush=True)
    r = subprocess.run(["python3", d + "/" + tag + "/check.py"], capture_output=True, text=True, timeout=110)
    print(r.stdout[-6000:] + r.stderr[-1500:], flush=True)
''')
print("wrote", n, "patches +", os.path.join(out, "_wrapper.py"))
