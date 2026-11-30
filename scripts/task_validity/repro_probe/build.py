"""Build repro-probe patches from a run's traces (M0 of docs/v15_plan.md).

usage: build.py <results dir> <out dir> [--rtrace <path to rtrace.py>] [--patches <results dir 2>]
--patches: apply that run's agent patch (results dir 2/patches/<task>.patch) instead of the gold patch; tasks with an
empty agent patch are skipped. probe.py still labels the patched copy GOLD (signal bench S2: does the repro's output
change between the original code and the agent's patch?).
--name probe.py: rebuild /tmp/probe.py instead of /tmp/repro.py (still written as .repro_probe/repro.py).
--agent-targets (with --patches): todo.md lists the agent patch's changed functions instead of gold's (REACH as the
agent could compute it at test time).
For every task whose trace wrote /tmp/repro.py (heredoc `cat > /tmp/repro.py <<'EOF'` or edit_file), writes
<out>/<task>.patch = the task's reference (gold) patch + new files under .repro_probe/:
  repro.py  the task's final repro, rebuilt from the trace
  todo.md   `FILE` `NAME` items for the functions/classes the gold patch changes (the bug site, for REACH)
  trace.py  the v15 tracer (submissions/v15_e4b/.../rtrace.py)
Run with run_probe.sh; score with analyze.py.
"""
import ast, collections, glob, json, os, re, subprocess, sys, tarfile

P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
res, out = sys.argv[1], sys.argv[2]
rtrace = sys.argv[sys.argv.index("--rtrace") + 1] if "--rtrace" in sys.argv else \
    os.path.join(P, "submissions/v15_e4b/skills/locate/scripts/scripts/rtrace.py")
agent_run = sys.argv[sys.argv.index("--patches") + 1] if "--patches" in sys.argv else None
os.makedirs(out, exist_ok=True)
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(os.path.join(P, "competition_data/tasks.jsonl"))}
NAME = sys.argv[sys.argv.index("--name") + 1] if "--name" in sys.argv else "repro.py"   # e.g. probe.py (v16 P1)
HD = re.compile(r"cat\s*>\s*/tmp/%s\s*<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\1[ \t]*(?:\n|$)" % re.escape(NAME), re.S)
HD2 = re.compile(r"cat\s*<<-?\s*['\"]?(\w+)['\"]?\s*>\s*/tmp/%s[^\n]*\n(.*?)\n\1[ \t]*(?:\n|$)" % re.escape(NAME), re.S)


def final_repro(trace_file):
    cur = None
    for s in json.load(open(trace_file))["steps"]:
        for tc in s.get("tool_calls") or []:
            a = tc.get("arguments") or {}
            if tc["function_name"] == "run_command":
                c = str(a.get("command", ""))
                for m in sorted(list(HD.finditer(c)) + list(HD2.finditer(c)), key=lambda m: m.start()):
                    cur = m.group(2) + "\n"
            elif tc["function_name"] == "edit_file" and (a.get("filepath") or a.get("file_path")) == "/tmp/" + NAME:
                o, n = a.get("old_string", ""), a.get("new_string", "")
                if cur is not None and o and cur.count(o) == 1:
                    cur = cur.replace(o, n)
    return cur


def is_test(p):
    b = os.path.basename(p)
    return bool(re.search(r"(^|/)(tests?|testing)/", p)) or b.startswith("test_") or b.endswith("_test.py") or b == "conftest.py"


def gold_targets(task):
    """[(file, name)] innermost def/class around each changed line of the original file ('' = module level)."""
    patch, out_t = task["patch"], []
    snap = tarfile.open(os.path.join(P, "competition_data/snapshots/%s.tgz" % task["instance_id"]))
    names = {m.name.lstrip("./"): m for m in snap.getmembers()}
    for sec in re.split(r"(?m)^(?=--- )", patch):
        m = re.match(r"--- a/(\S+)\n\+\+\+ b/(\S+)", sec)
        if not m or not m.group(1).endswith(".py") or is_test(m.group(1)):
            continue
        f = m.group(1)
        lines = set()
        for h in re.finditer(r"(?m)^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@.*\n((?:[ +\-\\].*\n?)*)", sec):
            ln = int(h.group(1))
            for body in h.group(3).splitlines():
                if body.startswith("-"):
                    lines.add(ln); ln += 1
                elif body.startswith("+"):
                    lines.add(max(ln - 1, 1))
                elif body.startswith(" "):
                    ln += 1
        try:
            src = snap.extractfile(names[f]).read().decode()
            tree = ast.parse(src)
        except Exception:
            out_t.append((f, "")); continue
        spans = [(n.lineno, n.end_lineno, n.name) for n in ast.walk(tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        got = set()
        for l in lines:
            inner = sorted([s for s in spans if s[0] <= l <= s[1]], key=lambda s: s[1] - s[0])
            got.add(".".join(x[2] for x in reversed(inner[:2])) if inner else "")
        out_t += [(f, n) for n in sorted(got)]
    return out_t


def new_file(path, text):
    lines = text.splitlines()
    return ("diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n" % (path, path, path, len(lines))
            + "".join("+" + l + "\n" for l in lines))


stats, meta = collections.Counter(), {}
rt = open(rtrace).read()
for tf in sorted(glob.glob(os.path.join(res, "groups/*/traces/trace_*.json"))):
    t = tf.split("trace_")[-1][:-5]
    repro = final_repro(tf)
    if repro is None:
        stats["no repro"] += 1
        continue
    tg = gold_targets(tasks[t])
    if agent_run and "--agent-targets" in sys.argv:   # REACH against the agent's own changed functions (test-time view)
        pf = os.path.join(agent_run, "patches", t + ".patch")
        ap = open(pf, errors="replace").read() if os.path.isfile(pf) else ""
        if ap.strip():
            tg = gold_targets({"instance_id": t, "patch": ap})
    todo = "".join("%d. `%s` `%s`: gold\n" % (i, f, n) if n else "%d. `%s`: gold (module level)\n" % (i, f)
                   for i, (f, n) in enumerate(tg, 1))
    g = tasks[t]["patch"]
    if agent_run:
        pf = os.path.join(agent_run, "patches", t + ".patch")
        g = open(pf, errors="replace").read() if os.path.isfile(pf) else ""
        if not g.strip():
            stats["empty agent patch"] += 1
            continue
    g = g if g.endswith("\n") else g + "\n"
    open(os.path.join(out, t + ".patch"), "w").write(
        g + new_file(".repro_probe/repro.py", repro) + new_file(".repro_probe/todo.md", todo or "none\n")
        + new_file(".repro_probe/trace.py", rt))
    meta[t] = {"gold_targets": tg}
    stats["repro"] += 1
json.dump(meta, open(os.path.join(out, "_meta.json"), "w"), indent=1)
print(dict(stats))
