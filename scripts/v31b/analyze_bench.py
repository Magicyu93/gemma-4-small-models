#!/usr/bin/env python3
"""Summarise results/v31b_timing/replay_bench.jsonl: per model latency, output tokens (visible + thinking), API speed,
and paired ratios on identical contexts (including E4B's own response at the same decision; vLLM's completion_tokens
already include thinking).
usage: analyze_bench.py [replay_bench.jsonl]
"""
import json, statistics as S, sys
from collections import defaultdict
from pathlib import Path

f = Path(sys.argv[1] if len(sys.argv) > 1 else "results/v31b_timing/replay_bench.jsonl")
rows = [json.loads(l) for l in f.open()]
ok = [r for r in rows if "err" not in r]
by = defaultdict(dict)
for r in ok:
    r["out"] = (r["completion_tokens"] or 0) + max(0, r["thinking_tokens"] or 0)
    by[(r["task"], r["depth"])][r["model"]] = r
models = sorted({r["model"] for r in ok})


def q(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))]


print(f"{len(ok)} ok rows, {len(rows) - len(ok)} errors, {len(by)} contexts")
print(f"{'model':22s} {'n':>3s} {'lat mean':>8s} {'lat med':>7s} {'lat p90':>7s} {'out mean':>8s} {'out med':>7s} "
      f"{'think mean':>10s} {'think p90':>9s} {'think>2048':>10s} {'tok/s':>6s} {'no call':>7s}")
for m in models:
    rs = [r for r in ok if r["model"] == m]
    lat = [r["latency_s"] for r in rs]
    out = [r["out"] for r in rs]
    th = [max(0, r["thinking_tokens"]) for r in rs]
    print(f"{m:22s} {len(rs):3d} {S.mean(lat):8.1f} {S.median(lat):7.1f} {q(lat, .9):7.1f} {S.mean(out):8.0f} "
          f"{S.median(out):7.0f} {S.mean(th):10.0f} {q(th, .9):9.0f} {sum(t > 2048 for t in th):10d} "
          f"{sum(out) / sum(lat):6.1f} {sum(not r['calls'] for r in rs):7d}")
e4b = [d[models[0]]["e4b_usage"].get("completion_tokens") for d in by.values() if models[0] in d and d[models[0]]["e4b_usage"]]
e4b = [x for x in e4b if x]
print(f"{'e4b (trace, same ctx)':22s} {len(e4b):3d} {'':8s} {'':7s} {'':7s} {S.mean(e4b):8.0f} {S.median(e4b):7.0f}")

print("\npaired on identical contexts (ratio of sums):")
pairs = [("gemma-4-31b-it", "gemma-4-26b-a4b-it")]
for a, b in pairs:
    both = [d for d in by.values() if a in d and b in d]
    if both:
        print(f"  {a} / {b}: n={len(both)} latency {sum(d[a]['latency_s'] for d in both) / sum(d[b]['latency_s'] for d in both):.2f}x"
              f"  output tokens {sum(d[a]['out'] for d in both) / max(1, sum(d[b]['out'] for d in both)):.2f}x")
for a in models:
    both = [d for d in by.values() if a in d and (d[a]["e4b_usage"] or {}).get("completion_tokens")]
    if both:
        cap = sum(min(d[a]["completion_tokens"] + min(2048, max(0, d[a]["thinking_tokens"])), 5120) for d in both)
        e = sum(d[a]["e4b_usage"]["completion_tokens"] for d in both)
        print(f"  {a} / e4b: n={len(both)} output tokens {sum(d[a]['out'] for d in both) / e:.2f}x "
              f"(thinking capped at 2048 as on Kaggle: {cap / e:.2f}x); prompt {S.mean(d[a]['prompt_tokens'] for d in both):.0f} tok")
for depth_name, sel in (("early (call 2)", lambda d: d == 2), ("mid (call 6-12)", lambda d: d != 2)):
    for m in models:
        rs = [r for r in ok if r["model"] == m and sel(r["depth"])]
        if rs:
            print(f"  {depth_name:16s} {m:20s} n={len(rs)} out mean {S.mean(r['out'] for r in rs):.0f} lat {S.mean(r['latency_s'] for r in rs):.1f}s")
