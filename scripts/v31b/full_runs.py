#!/usr/bin/env python3
"""Per-task comparison of the API full runs (31B, 26B-A4B via scripts/gemini_proxy.py --log) with E4B v16_a4 r1/r2 on the
same tasks: calls, output tokens (completion + thinking), API time excluding 429 waits (proxy log records inside the
task's trace time window), resolved."""
import json, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval")); import atif_events as A  # noqa
D = P / "results/v31b_timing"
def runrows(res):
    out = {}
    for f in sorted((res).glob("groups/*/task_results.jsonl")) or [res / "task_results.jsonl"]:
        for l in open(f):
            r = json.loads(l); out[r["instance_id"]] = r
    return out
def tok(trace):
    ev = A.load(trace); n = o = th = 0; seen = set(); t0 = t1 = None
    for e in ev:
        if e.ts: t0 = e.ts if t0 is None else min(t0, e.ts); t1 = e.ts if t1 is None else max(t1, e.ts)
        if e.usage and (e.author, e.ts) not in seen:
            seen.add((e.author, e.ts)); u = e.usage; n += 1
            o += u.get("completion_tokens") or 0
            th += max(0, (u.get("total_tokens") or 0) - (u.get("prompt_tokens") or 0) - (u.get("completion_tokens") or 0))
    return n, o + th, th, t0, t1
def proxy_time(log, t0, t1):
    recs = [json.loads(l) for l in open(log)]
    rs = [r for r in recs if t0 - 30 <= r["t"] <= t1 + 1 and r["status"] == 200]
    return sum(r["latency_s"] for r in rs), sum(r["wait_s"] for r in rs), len(rs)
runs = {"31b": (D / "full_31b", D / "proxy_31b.jsonl"), "26b": (D / "full_26b", D / "proxy_26b.jsonl"),
        "e4b_r1": (P / "results/v16_a4_e4b_fixed129", None), "e4b_r2": (P / "results/v16_a4_e4b_fixed129_r2", None)}
tasks = ["fastapi_14786", "rich_3471", "requests_6644", "rich_3905", "fastapi_14463", "fastapi_5077", "rich_3894", "rich_3130"]
rows = {}
for name, (res, plog) in runs.items():
    rr = runrows(res)
    for t in tasks:
        tr = next(iter(res.glob(f"**/trace_{t}.json")), None)
        if t not in rr or tr is None: continue
        n, out, th, t0, t1 = tok(tr)
        api = proxy_time(plog, t0, t1) if plog else (None, None, None)
        rows[(name, t)] = dict(resolved=rr[t]["resolved"], tool_calls=rr[t]["tool_calls"], llm=n, out=out, think=th,
                               dur=rr[t]["duration_seconds"], api_s=api[0], wait_s=api[1])
print(f"{'task':15s} " + " | ".join(f"{n:>26s}" for n in runs))
print(f"{'':15s} " + " | ".join(f"{'res calls out api_s':>26s}" for n in runs))
for t in tasks:
    cells = []
    for n in runs:
        r = rows.get((n, t))
        cells.append(f"{'-':>26s}" if r is None else f"{'Y' if r['resolved'] else 'n':>3s} {r['llm']:5d} {r['out']:7d} {(r['api_s'] if r['api_s'] is not None else r['dur']):8.0f}")
    print(f"{t:15s} " + " | ".join(cells))
for n in runs:
    rs = [rows[(n, t)] for t in tasks if (n, t) in rows]
    if rs:
        print(f"{n:7s} n={len(rs)} resolved {sum(r['resolved'] for r in rs)} calls/task {sum(r['llm'] for r in rs)/len(rs):.1f} "
              f"out/task {sum(r['out'] for r in rs)/len(rs):.0f} out/call {sum(r['out'] for r in rs)/sum(r['llm'] for r in rs):.0f} "
              f"think/task {sum(r['think'] for r in rs)/len(rs):.0f} " + (f"api_s/task {sum(r['api_s'] for r in rs)/len(rs):.0f}" if rs[0]['api_s'] is not None else f"local dur/task {sum(r['dur'] for r in rs)/len(rs):.0f}"))
json.dump({f"{k[0]}|{k[1]}": v for k, v in rows.items()}, open(D / "full_runs_summary.json", "w"), indent=1)
