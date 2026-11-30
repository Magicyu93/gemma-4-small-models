"""Score repro-probe outputs. usage: analyze.py <work dir> [<results dir of the run, for resolved>] [--json out]
Metrics (denominator = tasks of tasks.jsonl, 129):
  written      a repro existed            reach_fn  BASE run executed a function the gold patch changes
  sensitive    BASE and GOLD runs differ (exit, error or printed output)
  valid        BASE fails as an issue (trace verdict 'reproduced') and GOLD passes (exit 0)
  trace says OK  trace.py's planner verdict 'REPRO OK' -> how often valid (precision of the planner's gate)
"""
import collections, glob, json, os, re, sys
W = sys.argv[1]
res = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith("--") else None
resolved = {}
if res:
    resolved = {json.loads(l)["instance_id"]: json.loads(l)["resolved"] for l in open(os.path.join(res, "task_results.jsonl"))}
rows = {}
for f in sorted(glob.glob(os.path.join(W, "out/*.txt"))):
    t = os.path.basename(f)[:-4]
    txt = open(f).read()
    js = {}
    for line in txt.splitlines():
        if line.startswith("JSON "):
            d = json.loads(line[5:]); js[d["copy"]] = d
    if "BASE" not in js or "GOLD" not in js:
        rows[t] = None; continue
    b, g = js["BASE"], js["GOLD"]
    m = re.search(r"VERDICT: (.*)", txt)
    rows[t] = {"base": b["verdict"], "gold": g["verdict"], "reach_fn": b["reach_fn"], "reach_file": b["reach_file"],
               "sensitive": (b["rc"] != g["rc"]) or (b["sig"] != g["sig"]) or (b["out"] != g["out"]),
               "valid": b["verdict"] == "reproduced" and g["rc"] == 0,
               "trace_ok": bool(m and m.group(1).startswith("REPRO OK")), "trace_verdict": (m.group(1)[:40] if m else "none")}
ok = {t: r for t, r in rows.items() if r}
n = len(ok)
C = lambda k: sum(1 for r in ok.values() if r[k])
print("probed %d (errors %d)" % (n, len(rows) - n))
for k in ("reach_file", "reach_fn", "sensitive", "valid", "trace_ok"):
    print("  %-10s %3d / %d" % (k, C(k), n))
to = [r for r in ok.values() if r["trace_ok"]]
print("  trace OK -> valid: %d / %d" % (sum(r["valid"] for r in to), len(to)))
print("  valid -> trace OK: %d / %d" % (sum(r["trace_ok"] for r in ok.values() if r["valid"]), C("valid")))
print("base verdicts:", dict(collections.Counter(r["base"] for r in ok.values())))
fb = [r for r in ok.values() if r["base"] != "passes" and r["gold"] == r["base"] and not r["valid"]]
print("trace verdicts:", dict(collections.Counter(r["trace_verdict"] for r in ok.values())))
print("valid & reach_fn:", sum(1 for r in ok.values() if r["valid"] and r["reach_fn"]), "| sensitive & reach_fn:",
      sum(1 for r in ok.values() if r["sensitive"] and r["reach_fn"]))
if resolved:
    print("resolved among valid: %d / %d" % (sum(resolved.get(t, False) for t, r in ok.items() if r["valid"]), C("valid")))
if "--json" in sys.argv:
    json.dump(rows, open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)
