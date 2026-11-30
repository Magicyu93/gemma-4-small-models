"""Shared trace helpers for the agent-written-test analysis (v12 smoke, v13, v14, v15)."""
import glob, json, os, re
P = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))  # repo root
RUNS = {  # key: (results dir, test file names the agents wrote)
    "v12s2": ("smoke2_suite_v12_e4b", ["tests/test_swe_issue.py", "/tmp/test_issue.py", "/workspace/tests/test_swe_issue.py"]),
    "v13": ("v13_e4b_fixed129", ["/tmp/test_issue.py"]),
    "v14": ("v14_e4b_fixed129", ["/tmp/repro.py"]),
    "v15": ("v15_e4b_fixed129", ["/tmp/repro.py"]),
    "v15r2": ("v15_e4b_fixed129_r2", ["/tmp/repro.py"]),
}
TASKS = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P + "/competition_data/tasks.jsonl")}


def clean(o):
    return o.replace("\\\\n", "\n").replace("\\n", "\n").replace("\\'", "'")


def obs_text(s):
    o = s.get("observation")
    return clean(str(o)) if o else ""


def author_of(s):
    m = re.search(r"'author': '(\w+)'", str(s.get("observation") or "") + str(s.get("extra") or ""))
    return m.group(1) if m else None


def elapsed_of(s):
    m = re.search(r"'elapsed_s': ([\d.]+)", str(s.get("observation") or "") + str(s.get("extra") or ""))
    return float(m.group(1)) if m else None


def heredocs(cmd, names):
    out = []
    for n in names:
        e = re.escape(n)
        for pat in (r"cat\s*>\s*%s\s*<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\1[ \t]*(?:\n|$)" % e,
                    r"cat\s*<<-?\s*['\"]?(\w+)['\"]?\s*>\s*%s[^\n]*\n(.*?)\n\1[ \t]*(?:\n|$)" % e):
            for m in re.finditer(pat, cmd, re.S):
                out.append((m.start(), m.group(2) + "\n"))
    return [t for _, t in sorted(out)]


def walk(run):
    """Yield (task, steps) for a run; every step gets _author and _t (elapsed seconds, carried forward)."""
    d = os.path.join(P, "results", RUNS[run][0])
    for f in sorted(glob.glob(d + "/traces/trace_*.json")):
        t = os.path.basename(f)[6:-5]
        steps = json.load(open(f))["steps"]
        au, el = None, 0.0
        # an agent step's author is the author of the tool results that follow it
        for i, s in enumerate(steps):
            a = author_of(s)
            if a is None and s.get("source") == "agent":
                for s2 in steps[i + 1:i + 6]:
                    a = author_of(s2)
                    if a or s2.get("source") == "agent":
                        break
            au = a or au
            el = elapsed_of(s) or el
            s["_author"], s["_t"] = au, el
        yield t, steps


def writes(steps, names):
    """[(step index, author, t, text)] every version of the test file."""
    out, cur = [], None
    for i, s in enumerate(steps):
        for tc in s.get("tool_calls") or []:
            a = tc.get("arguments") or {}
            fn = tc["function_name"]
            if fn == "run_command":
                for txt in heredocs(str(a.get("command", "")), names):
                    cur = txt; out.append((i, s["_author"], s["_t"], cur))
            elif fn == "write_file" and str(a.get("filepath") or a.get("file_path")) in names:
                cur = str(a.get("content", "")); out.append((i, s["_author"], s["_t"], cur))
            elif fn == "edit_file" and str(a.get("filepath") or a.get("file_path")) in names:
                o, n = a.get("old_string", ""), a.get("new_string", "")
                if cur is not None and o and cur.count(o) == 1:
                    cur = cur.replace(o, n); out.append((i, s["_author"], s["_t"], cur))
    return out


def resolved(run):
    d = os.path.join(P, "results", RUNS[run][0], "task_results.jsonl")
    return {json.loads(l)["instance_id"]: bool(json.loads(l)["resolved"]) for l in open(d)}
