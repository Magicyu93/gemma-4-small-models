"""Per (run, task): test versions, in-trace verdicts, timing. -> data.json"""
import json, re, collections, statistics as st
from common import *
V112 = set(open(P + "/task_lists/gradeable_correct_deps.txt").read().split())
out = {}
for run in RUNS:
    res = resolved(run); rows = {}
    for t, steps in walk(run):
        w = writes(steps, RUNS[run][1])
        ev = []   # (i, author, t, kind, text)
        for i, s in enumerate(steps):
            o = obs_text(s)
            if not o: continue
            # suite.py (v13 explorer) / v12 test_writer check
            m = re.search(r"=== BEHAVIOUR TEST \(on the code before any change[^\n]*\n([^\n]*)((?:\n    [^\n]*)*)", o)
            if m: ev.append((i, s["_author"], s["_t"], "base", m.group(1)[:80], m.group(2)[:400]))
            m = re.search(r"BEHAVIOUR TEST \((?:/workspace/)?(?:/tmp/|tests/)[^\n]*\n(?:without your change: )?([^\n]*)((?:\n    [^\n]*)*)(?:\nwith your patch: ([^\n]*)((?:\n    [^\n]*)*))?", o)
            if m: ev.append((i, s["_author"], s["_t"], "check", m.group(1)[:80], m.group(2)[:400], (m.group(3) or "")[:80], (m.group(4) or "")[:400]))
            m = re.search(r"=== REPRO \(/tmp/repro.py: run on the original[^\n]*\n(?:without your change: )?([^\n]*)(?:\n(?!===)(?!with your patch)[^\n]*)*(?:\nwith your patch: ([^\n]*))?", o)
            if m: ev.append((i, s["_author"], s["_t"], "check", m.group(1)[:80], "", (m.group(2) or "")[:80], ""))
            m = re.search(r"(?m)^RESULT: ([^\n]*)", o); m2 = re.search(r"(?m)^VERDICT: ([^\n]*)", o)
            if m and m2 and "=== REPRO (/tmp/repro.py on a clean copy" in o:
                ev.append((i, s["_author"], s["_t"], "trace", m.group(1)[:80], m2.group(1)[:60]))
            m = re.search(r"(?m)^CHECK RESULT: ([^\n]*)", o)
            if m: ev.append((i, s["_author"], s["_t"], "result", m.group(1)[:60]))
        calls = collections.Counter(); tmax = collections.defaultdict(float); tmin = {}
        for s in steps:
            a = s["_author"]
            calls[a] += len(s.get("tool_calls") or [])
            if a: tmax[a] = max(tmax[a], s["_t"]); tmin.setdefault(a, s["_t"])
        rows[t] = {"resolved": res.get(t, False), "v112": t in V112, "writes": [(i, a, tt, txt) for i, a, tt, txt in w],
                   "ev": ev, "calls": dict(calls), "tmax": dict(tmax), "tmin": tmin, "total_t": steps[-1]["_t"], "nsteps": len(steps)}
    out[run] = rows
    n = len(rows); wr = [r for r in rows.values() if r["writes"]]
    print("== %s tasks %d resolved %d | test written %d | versions median %s max %d | authors of versions %s" % (
        run, n, sum(r["resolved"] for r in rows.values()), len(wr),
        st.median([len(r["writes"]) for r in wr]) if wr else "-", max([len(r["writes"]) for r in wr] or [0]),
        dict(collections.Counter(a for r in wr for _, a, _, _ in r["writes"]))))
json.dump(out, open("data.json", "w"))
