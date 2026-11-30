#!/usr/bin/env python3
"""What-if for per-task limits, from real traces: for each (max_time_minutes T, max_tool_calls C) cut every task where
it would have stopped (T minutes of agent wall time or the C-th counted tool call, whichever comes first), then report
  * mean per-task time = setup + capped agent time (setup = phase-1 wall - agent time, from the Kaggle summary,
    or --setup seconds),
  * projected total for N tasks (+ model load) against the 12 h limit,
  * solves kept: a resolved task counts as kept if its last landed edit_file happened before the cut (the harness
    grades the working-tree diff when a task is cut), "lost" otherwise.
Calls counted as tool calls = every tool call except submit_patch / get_status (approximation of the harness rule).

usage: simulate_caps.py RESULTS_DIR [--summary summary.jsonl --model NAME] [--setup 30] [--n 120] [--load 900]
"""
import json, glob, sys
from pathlib import Path

args = sys.argv[1:]
opt = lambda k, d: args[args.index(k) + 1] if k in args else d
res_dir = Path(args[0])
N, LOAD, SETUP = int(opt("--n", "120")), float(opt("--load", "900")), float(opt("--setup", "30"))
summary, model = opt("--summary", None), opt("--model", None)

setup_by_task = {}
if summary:
    for l in open(summary):
        d = json.loads(l)
        if d.get("event") == "task" and (model is None or d["model"] == model) and d.get("phase1_s", -1) > 0:
            setup_by_task[d["task"]] = max(0.0, d["phase1_s"] - d["agent_s"])

resolved = {}
for f in glob.glob(str(res_dir / "**/task_results.jsonl"), recursive=True) + glob.glob(str(res_dir / "**/results.json*"), recursive=True):
    try:
        for l in open(f):
            r = json.loads(l)
            if isinstance(r, dict) and "instance_id" in r:
                resolved[r["instance_id"]] = (bool(r.get("resolved")), r.get("duration_seconds"))
    except Exception:
        pass

tasks = []
for f in sorted(set(glob.glob(str(res_dir / "**/trace_*.json"), recursive=True))):
    t = Path(f).stem[len("trace_"):]
    if any(x["task"] == t for x in tasks):
        continue
    d = json.load(open(f))
    stamps, calls = [], []
    for s in d["steps"]:
        for tc in s.get("tool_calls") or []:
            ts = (tc.get("extra") or {}).get("timestamp")
            if ts:
                obs = json.dumps(s.get("observation") or "")[:400].lower()
                calls.append((ts, tc["function_name"], tc["function_name"] == "edit_file" and "'status': 'ok'" in obs.replace('\\"', "'").replace('"', "'")))
        ts = (s.get("extra") or {}).get("timestamp")
        if ts:
            stamps.append(ts)
    if not stamps:
        continue
    t0 = min(stamps)
    ok, dur = resolved.get(t, (False, None))
    end = dur if dur else max(stamps) - t0
    tasks.append({"task": t, "resolved": ok, "end": end,
                  "calls": [(ts - t0, name, landed) for ts, name, landed in calls]})

print(f"{len(tasks)} tasks, resolved {sum(x['resolved'] for x in tasks)}; mean natural agent time {sum(x['end'] for x in tasks) / max(1, len(tasks)):.0f}s;"
      f" setup {'from summary' if setup_by_task else f'{SETUP:.0f}s assumed'}; N={N}, load {LOAD:.0f}s")
print(f"{'T min':>5s} {'C':>4s} {'mean task s':>11s} {'total h':>7s} {'fits 12h':>8s} {'kept':>4s} {'lost':>4s} {'cut tasks':>9s}")
for T in (4, 4.5, 5, 5.5, 6, 7, 8):
    for C in (20, 28, 40, 100):
        tot = kept = lost = cut = 0
        for x in tasks:
            counted = [c for c in x["calls"] if c[1] not in ("submit_patch", "get_status")]
            t_c = counted[C][0] if len(counted) > C else float("inf")  # the (C+1)-th call is refused
            stop = min(T * 60, t_c, x["end"])
            cut += stop < x["end"] - 1
            tot += stop + setup_by_task.get(x["task"], SETUP)
            if x["resolved"]:
                if stop >= x["end"] - 1:
                    kept += 1
                else:
                    last_edit = max([c[0] for c in x["calls"] if c[2]] or [float("inf")])
                    kept += last_edit < stop
                    lost += last_edit >= stop
        mean = tot / len(tasks)
        total_h = (N * mean + LOAD) / 3600
        print(f"{T:5.1f} {C:4d} {mean:11.0f} {total_h:7.1f} {'yes' if total_h < 11.5 else ('TIGHT' if total_h < 12 else 'NO'):>8s} {kept:4d} {lost:4d} {cut:9d}")
