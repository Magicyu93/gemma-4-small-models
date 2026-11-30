#!/usr/bin/env python3
"""One table for a few runs: resolved (all 129 / valid 112 / valid 47 / the 24 bench tasks), how tasks ended, edit_file
ok/failed, helper commands sent as tool calls, restarts; then which valid-112 tasks each run solved that the baseline
runs never did, and which usually-solved ones it missed.

usage: compare_runs.py <run> [<run> ...]      (names under results/; baselines are added automatically)
"""
import collections
import json
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

BASE = ["v16_a4_e4b_fixed129", "v16_a4_e4b_fixed129_r2", "v16_a4t4096_e4b_fixed129", "v18_e4b_fixed129_r2",
        "v18_a2_e4b_fixed129_r1"]
BENCH = set("fastapi_11194 fastapi_14301 fastapi_14303 fastapi_14372 fastapi_14455 fastapi_14458 fastapi_14463 "
            "fastapi_14492 fastapi_14786 fastapi_14794 fastapi_9425 rich_3006 requests_6644 requests_7205 requests_7309 "
            "requests_7315 requests_7427 rich_2725 rich_3454 rich_3468 rich_3518 rich_3882 rich_3905 rich_4077".split())
valid = set((P / "task_lists/gradeable_correct_deps.txt").read_text().split())
v47 = set()
for name in ("valid47.txt", "valid47_ids.txt"):
    f = P / "task_lists" / name
    if f.exists():
        v47 = set(f.read_text().split())
runs = [r for r in sys.argv[1:]]
rows = {}
for r in BASE + [x for x in runs if x not in BASE]:
    f = P / "results" / r / "task_results.jsonl"
    if not f.exists():
        continue
    res = {}
    for l in f.read_text().splitlines():
        if l.strip():
            j = json.loads(l)
            res[j["instance_id"]] = j
    ends = collections.Counter()
    ok = bad = malformed = restarts = said = 0
    for t, j in res.items():
        err = str(j.get("error") or "")
        ends["time" if "timeout" in err else "overflow" if "ontext" in err else "turns" if "turn" in err else
             "other error" if err else "ended"] += 1
        p = P / "results" / r / "traces" / f"trace_{t}.json"
        if not p.exists():
            continue
        ev = A.load(p)
        for e in ev:
            if e.kind == "call" and e.peer is not None:
                if e.tool == "edit_file":
                    if e.peer.result_json().get("status") == "ok":
                        ok += 1
                    else:
                        bad += 1
                if "This attempt is over" in (e.peer.content or ""):
                    restarts += 1
            elif e.kind in ("final", "text"):
                c = (e.content or "").strip()
                malformed += c.startswith("<|tool_call>")
                said += c.strip(".").upper() == "RESTART"
    solved = {t for t, j in res.items() if j.get("resolved")}
    rows[r] = dict(n=len(res), solved=solved, ends=ends, ok=ok, bad=bad, malformed=malformed, restarts=restarts, said=said)

print("%-30s %5s %8s %7s %7s | %-34s | %-13s | %s" % ("run", "all", "valid112", "valid47", "bench24", "ended / time / overflow / turns", "edits ok/fail", "malformed, restart asked/said"))
for r, x in rows.items():
    s = x["solved"]
    print("%-30s %2d/%-3d %8d %7s %7d | %-34s | %5d /%5d | %d, %d/%d%s" % (
        r, len(s), x["n"], len(s & valid), len(s & v47) if v47 else "-", len(s & BENCH),
        "%d / %d / %d / %d" % (x["ends"]["ended"], x["ends"]["time"], x["ends"]["overflow"], x["ends"]["turns"]),
        x["ok"], x["bad"], x["malformed"], x["restarts"], x["said"], "   <- baseline" if r in BASE else ""))
base_any = set().union(*[rows[r]["solved"] for r in BASE if r in rows]) & valid
base_cnt = collections.Counter(t for r in BASE if r in rows for t in rows[r]["solved"] & valid)
nb = sum(1 for r in BASE if r in rows)
for r in runs:
    if r not in rows:
        continue
    s = rows[r]["solved"] & valid
    print("\n%s (valid112 %d):" % (r, len(s)))
    print("   solved, never solved by the %d baselines: %s" % (nb, " ".join(sorted(s - base_any)) or "-"))
    print("   missed, solved by at least %d of the %d baselines: %s" % (nb - 1, nb, " ".join(sorted(t for t in base_any - s if base_cnt[t] >= nb - 1)) or "-"))
