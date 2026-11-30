"""Edit mechanics per run: edit_file calls and swe.py shell edits (edit/insert/undo), outcomes, loops, submits.
usage: edit_stats.py <results dir> [<results dir> ...] [--tasks t1,t2,...]
A failed edit = edit_file error, or a shell edit that changed nothing (no text, parse undone, refused repeat,
no-change, bad range). Streak = consecutive failed edits with no other call between them.
"""
import collections, glob, json, os, sys

only = set(sys.argv[sys.argv.index("--tasks") + 1].split(",")) if "--tasks" in sys.argv else None
runs = [a for a in sys.argv[1:] if not a.startswith("--") and (only is None or a != ",".join(sorted(only)))]
runs = [r for r in runs if os.path.isdir(r)]


def pairs(steps):
    q, out = collections.deque(), []
    for s in steps:
        for tc in s.get("tool_calls") or []:
            q.append(tc)
        o = s.get("observation") or {}
        if (o.get("extra") or {}).get("tool_name") and q:
            out.append((q.popleft(), str(o.get("content", ""))))
    return out


def edit_kind(tc, obs):
    f = tc["function_name"]
    if f == "edit_file":
        return "ok" if '"status": "ok"' in obs and "error" not in obs[:60] else "fail"
    if f == "run_command":
        c = str((tc.get("arguments") or {}).get("command", "")).strip()
        if c.split()[:1] in (["edit"], ["insert"], ["undo"]):
            if "Edited " in obs or "Inserted into" in obs or "Restored " in obs:
                return "ok"
            return "fail"
    return None


def reason(tc, obs):
    if tc["function_name"] == "edit_file":
        return "not found" if "not found" in obs else "ambiguous" if "occurs" in obs else "other"
    for k, v in (("No new text", "no text"), ("EDIT UNDONE", "parse undone"), ("already ran exactly", "repeat refused"),
                 ("No change", "no change"), ("are not inside", "bad range"), ("Usage", "usage")):
        if k in obs:
            return v
    return "other"


for r in runs:
    res = {}
    for f in glob.glob(os.path.join(r, "**/task_results.jsonl"), recursive=True):
        for l in open(f):
            x = json.loads(l)
            res[x["instance_id"]] = bool(x.get("resolved"))
    C, why, n = collections.Counter(), collections.Counter(), 0
    for tf in glob.glob(os.path.join(r, "groups/*/traces/trace_*.json")):
        t = tf.split("trace_")[-1][:-5]
        if only and t not in only:
            continue
        n += 1
        P = pairs(json.load(open(tf))["steps"])
        ks = [edit_kind(tc, o) for tc, o in P]
        names = [tc["function_name"] for tc, o in P]
        C["calls"] += len(P)
        C["edits"] += sum(k is not None for k in ks)
        C["failed"] += sum(k == "fail" for k in ks)
        for (tc, o), k in zip(P, ks):
            if k == "fail":
                why[reason(tc, o)] += 1
        streak = best = 0
        for k in ks:
            if k == "fail":
                streak += 1; best = max(best, streak)
            elif k is not None or True:
                streak = 0 if k != "fail" else streak
        C["tasks with a 5+ failed-edit streak"] += best >= 5
        C["tasks with >=8 failed edits"] += sum(k == "fail" for k in ks) >= 8
        C["tasks with no successful edit"] += not any(k == "ok" for k in ks)
        C["tasks with no submit_patch"] += "submit_patch" not in names
        C["edit_file calls"] += names.count("edit_file")
        C["resolved"] += bool(res.get(t))
    print(f"{r}: {n} tasks")
    e = C["edits"]
    print(f"  edits {e}, failed {C['failed']} ({100 * C['failed'] / e:.0f}%)" if e else "  no edits")
    for k in ("tasks with a 5+ failed-edit streak", "tasks with >=8 failed edits", "tasks with no successful edit",
              "tasks with no submit_patch", "edit_file calls", "calls", "resolved"):
        print(f"  {k}: {C[k]}")
    print("  failure reasons:", dict(why.most_common()))
