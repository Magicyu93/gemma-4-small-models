#!/usr/bin/env python3
"""What would a grace period cost and save? Rule: once one attempt has finished cleanly (review without flags, then
DONE), the other attempt gets G more seconds. From v24* traces: per task the DONE times, which attempt's patch was
submitted, and the outcome. A resolved task counts as put at risk when the submitted patch came from an attempt that
was still working at first-finish + G (upper bound: the first finisher's patch may be right as well).
usage: grace_sim.py <run dir> ..."""
import glob, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

rows = []
for d in sys.argv[1:]:
    res = {}
    for f in glob.glob(d + "/task_results.jsonl") or glob.glob(d + "/groups/*/task_results.jsonl"):
        for l in open(f):
            if l.strip():
                j = json.loads(l); res[j["instance_id"]] = j
    seen = set()
    for p in sorted(glob.glob(d + "/traces/trace_*.json") or glob.glob(d + "/groups/*/traces/trace_*.json")):
        t = p.split("trace_")[1][:-5]
        if t in seen or t not in res:
            continue
        seen.add(t)
        ev = A.load(p)
        fin, clean = {}, {}
        for e in ev:
            k = e.author[len("attempt_")] if e.author.startswith("attempt_") else None
            if k and e.kind in ("final", "text") and (e.content or "").strip().strip(".").upper() == "DONE":
                fin[k] = e.t
            if k and e.kind == "call" and e.peer is not None and "No flags." in (e.peer.content or ""):
                clean[k] = e.t
        pc = [e for e in ev if e.kind == "call" and e.author == "picker" and e.peer is not None]
        pick = next((e for e in pc if e.tool == "run_skill_script"), None)
        po = (pick.peer.content or "") if pick else ""
        ch = [str(e.args.get("command", "")) for e in pc if e.tool == "run_command" and "choose" in str(e.args.get("command", ""))]
        m = re.search(r"Only attempt (\d)|Attempt (\d) finished", po)
        which = ch[-1].strip()[-1] if ch else (m.group(1) or m.group(2)) if m else "same" if "same change" in po else "?"
        rows.append(dict(task=t, ok=bool(res[t]["resolved"]), dur=res[t]["duration_seconds"], fin=fin, clean=clean, which=which))
n = len(rows)
print("%d tasks, resolved %d, mean duration %.0f s" % (n, sum(r["ok"] for r in rows), sum(r["dur"] for r in rows) / n))
for G in (60, 90, 120, 180):
    risk, saved = [], 0.0
    for r in rows:
        cf = {k: r["fin"][k] for k in r["fin"] if k in r["clean"]}          # attempts that finished cleanly
        if not cf:
            continue
        first_k = min(cf, key=cf.get); cut = cf[first_k] + G
        other = "2" if first_k == "1" else "1"
        other_end = r["fin"].get(other)
        end_now = max(list(r["fin"].values()) + [0]) if len(r["fin"]) == 2 else r["dur"] - 20
        if other_end is None or other_end > cut:
            saved += max(0.0, min(end_now, r["dur"]) - cut)
            if r["ok"] and r["which"] == other:
                risk.append(r["task"])
    print("  grace %3d s: mean duration -%3.0f s per task | resolved tasks put at risk: %d %s" % (G, saved / n, len(risk), " ".join(risk)))
