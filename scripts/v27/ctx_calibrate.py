#!/usr/bin/env python3
"""How well can the helper script estimate an attempt's prompt size from what it sees (its own commands and outputs),
and what would a context cap cost? Reads the traces of full runs made without compaction.
usage: python3 -B scripts/v27/ctx_calibrate.py <run folder> [<run folder> ...]"""
import glob, json, re, sys, collections

HELPER = {"search", "view", "tests", "review", "pytest", "grep", "repro", "choose"}
THRESH = 14336
valid = set(open("task_lists/gradeable_correct_deps.txt").read().split())


def obs_text(s):
    o = s.get("observation")
    if not o:
        return ""
    c = o.get("content") if isinstance(o, dict) else o
    return c if isinstance(c, str) else json.dumps(c)


def attempts(trace):
    per = collections.defaultdict(list)
    for s in trace["steps"]:
        tc = (s.get("tool_calls") or [None])[0]
        a = ((tc or {}).get("extra") or {}).get("author") or (s.get("extra") or {}).get("author")
        if not a or not a.startswith("attempt"):
            continue
        pt = (s.get("metrics") or {}).get("prompt_tokens") or 0
        vis = inv = 0
        kind = "text"
        if tc:
            args = tc.get("arguments") or {}
            txt = obs_text(s)
            cmd = args.get("command", "") if tc["function_name"] == "run_command" else ""
            word = re.sub(r"^\s*cd\s+\S+\s*&&\s*", "", cmd).split(" ")[0].split("\n")[0] if cmd else ""
            if word in HELPER:
                kind = "helper"; vis = len(cmd) + len(txt)
            else:
                kind = tc["function_name"]; inv = len(json.dumps(args)) + len(txt)
                if kind == "edit_file" and '\\"status\\": \\"ok\\"' not in txt and '"status": "ok"' not in txt:
                    kind = "edit_failed"
        per[a].append({"pt": pt, "vis": vis, "inv": inv, "kind": kind})
    return per


rows = []          # (prompt tokens of the call, visible chars before it, invisible chars before it)
atts = []
for run in sys.argv[1:]:
    res = {}
    for f in glob.glob(run + "/groups/*/task_results.jsonl"):
        for l in open(f):
            r = json.loads(l); res[r["instance_id"]] = r
    for f in glob.glob(run + "/groups/*/traces/trace_*.json"):
        tid = re.search(r"trace_(.+)\.json", f).group(1)
        if tid not in valid or tid not in res:
            continue
        for a, steps in attempts(json.load(open(f))).items():
            v = i = 0
            seq = []
            for s in steps:
                if s["pt"]:
                    rows.append((s["pt"], v, i)); seq.append((s["pt"], v, i, s["kind"]))
                v += s["vis"]; i += s["inv"]
            atts.append({"task": tid, "run": run, "att": a, "seq": seq, "resolved": bool(res[tid]["resolved"])})

import numpy as np
A = np.array([[1, r[1], r[2]] for r in rows], float); y = np.array([r[0] for r in rows], float)
coef, *_ = np.linalg.lstsq(A, y, rcond=None)
pred = A @ coef
print("calls %d in %d attempts | prompt tokens ~ %.0f + visible chars / %.2f + other chars / %.2f | error: median %.0f, 90%% %.0f tokens"
      % (len(rows), len(atts), coef[0], 1 / coef[1], 1 / coef[2], np.median(abs(pred - y)), np.percentile(abs(pred - y), 90)))
over = [a for a in atts if any(p >= THRESH for p, *_ in a["seq"])]
sess = collections.defaultdict(list)
for a in atts:
    sess[(a["run"], a["task"])].append(a)
s_over = [k for k, v in sess.items() if any(a in over for a in v)]
print("attempts reaching %d tokens: %d of %d (%.0f%%); sessions with one: %d of %d (%.0f%%); resolved among those sessions: %d"
      % (THRESH, len(over), len(atts), 100 * len(over) / len(atts), len(s_over), len(sess), 100 * len(s_over) / len(sess),
         sum(sess[k][0]["resolved"] for k in s_over)))
base, cv = coef[0], coef[1]
print("\ncap on the helper's own estimate (%.0f + visible chars / %.2f):" % (base, 1 / cv))
print("  cap    attempts stopped   still reach %d   (of them: no helper call in time)   resolved sessions whose last landed edit comes after the stop" % THRESH)
for cap in (9000, 10000, 11000, 12000, 13000):
    stopped = still = late = 0
    lost = set()
    for a in atts:
        stop_at = None
        for n, (p, v, i, k) in enumerate(a["seq"]):
            if k == "helper" and base + cv * v >= cap:      # the helper answers "finish now" from this call on
                stop_at = n; break
        cross = next((n for n, (p, *_r) in enumerate(a["seq"]) if p >= THRESH), None)
        if stop_at is not None:
            stopped += 1
        if cross is not None and (stop_at is None or cross <= stop_at + 2):
            still += 1
        if a["resolved"] and stop_at is not None:
            last_edit = max((n for n, (p, v, i, k) in enumerate(a["seq"]) if k == "edit_file"), default=None)
            if last_edit is not None and last_edit > stop_at:
                lost.add((a["run"], a["task"], a["att"]))
    print("  %5d   %4d (%.0f%%)        %4d (%.0f%%)                                      %d attempt(s) in resolved sessions"
          % (cap, stopped, 100 * stopped / len(atts), still, 100 * still / len(atts), len(lost)))
