#!/usr/bin/env python3
"""Repeat rate by prompt length (2026-11-24, docs/context_length_findings.md).

For every model call in a run's ATIF traces, bucket by the call's prompt_tokens and report
  - exact repeat: same function + same arguments as an earlier call in the same task
  - failed-edit re-send: an edit_file call identical to an earlier edit_file whose result was an error
  - resolved share of the calls in each bucket (calls from tasks that were resolved)

usage: python3 scripts/eval/context_repeats.py <run> [<run> ...]      (run = folder name under results/)
"""
import collections
import glob
import json
import sys

B = [(0, 5000), (5000, 10000), (10000, 15000), (15000, 20000), (20000, 40000)]


def bucket(pt):
    return next(i for i, (lo, hi) in enumerate(B) if lo <= pt < hi)


def main(runs):
    tot, rep, fe, fer, res = (collections.Counter() for _ in range(5))
    tasks = 0
    for run in runs:
        resolved = {}
        for l in open(f"results/{run}/task_results.jsonl"):
            r = json.loads(l)
            resolved[r["instance_id"]] = r["resolved"]
        for f in glob.glob(f"results/{run}/groups/*/traces/trace_*.json"):
            tid = f.split("trace_")[1][:-5]
            tasks += 1
            seen, failed_edits = set(), set()
            for s in json.load(open(f))["steps"]:
                for c in s.get("tool_calls") or []:
                    pt = ((c.get("extra") or {}).get("usage") or {}).get("prompt_tokens")
                    key = c["function_name"] + json.dumps(c["arguments"], sort_keys=True)
                    if not pt:
                        seen.add(key)
                        continue
                    b = bucket(pt)
                    tot[b] += 1
                    res[b] += bool(resolved.get(tid))
                    if key in seen:
                        rep[b] += 1
                    if c["function_name"] == "edit_file":
                        fe[b] += 1
                        if key in failed_edits:
                            fer[b] += 1
                        obs = json.dumps(s.get("observation", "")).lower()
                        if "error" in obs or "not found" in obs:
                            failed_edits.add(key)
                    seen.add(key)
    print("runs: %s (%d tasks)" % (", ".join(runs), tasks))
    print("%-10s %6s %8s %14s %14s" % ("prompt", "calls", "repeat", "failed-edit", "from resolved"))
    for i, (lo, hi) in enumerate(B):
        if not tot[i]:
            continue
        label = "%dk-%s" % (lo // 1000, "%dk" % (hi // 1000) if hi < 40000 else "27k")
        print("%-10s %6d %7.0f%% %13.0f%% %13.0f%%" % (label, tot[i], 100 * rep[i] / tot[i],
                                                       100 * fer[i] / max(fe[i], 1), 100 * res[i] / tot[i]))


if __name__ == "__main__":
    main(sys.argv[1:])
