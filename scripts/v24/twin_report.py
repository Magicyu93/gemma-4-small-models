#!/usr/bin/env python3
"""v24 mechanics from the traces: per task, how each attempt ended (DONE, time, other text), its edits, commands sent
without the cd or edits without the folder, how the picker decided, and the outcome.

usage: twin_report.py <run dir> [<run dir> ...]     (dirs with task_results.jsonl + traces/, or bench24 g0/g1 pairs)
"""
import collections
import json
import re
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

rows = []
for d in sys.argv[1:]:
    d = Path(d)
    res = {}
    for f in [d / "task_results.jsonl"] + sorted(d.glob("groups/*/task_results.jsonl")):
        if f.exists():
            for l in f.read_text().splitlines():
                if l.strip():
                    j = json.loads(l)
                    res[j["instance_id"]] = j
    traces = {p.name[6:-5]: p for p in list(d.glob("traces/trace_*.json")) + list(d.glob("groups/*/traces/trace_*.json"))}
    for t, p in sorted(traces.items()):
        ev = A.load(p)
        r = dict(task=t, ok=bool(res.get(t, {}).get("resolved")), err=str(res.get(t, {}).get("error") or "")[:30],
                 dur=round(res.get(t, {}).get("duration_seconds") or 0), nudges=sum(e.kind == "nudge" for e in ev))
        for k in ("1", "2"):
            a = "attempt_" + k
            calls = [e for e in ev if e.kind == "call" and e.author == a and e.peer is not None]
            out = lambda e: (e.peer.content or "")
            edits = [e for e in calls if e.tool == "edit_file"]
            ok = [e for e in edits if e.peer.result_json().get("status") == "ok"]
            finals = [e for e in ev if e.kind in ("final", "text") and e.author == a]
            last = finals[-1] if finals else None
            txt = (last.content or "").strip() if last else ""
            end = "none" if last is None else "DONE" if txt.strip(".").upper() == "DONE" else "malformed" if txt.startswith("<|tool_call>") else "text"
            r["a" + k] = dict(
                calls=len(calls), ok=len(ok), bad=len(edits) - len(ok), end=end, end_t=round(last.t) if last else None,
                first_ok=round(ok[0].t) if ok else None,
                timeup=sum("time for this attempt is over" in out(e) for e in calls),
                nocd=sum("only works inside your own copy" in out(e) for e in calls),
                moved=sum("was moved into your copy" in out(e) for e in calls),
                noprefix=sum(1 for e in edits if not str(e.args.get("filepath", "")).lstrip("./").replace("/workspace/", "").startswith("w" + k + "/")),
                wrongtree=sum(1 for e in edits if str(e.args.get("filepath", "")).lstrip("./").replace("/workspace/", "").startswith("w" + ("2" if k == "1" else "1") + "/")),
                raw=sum(1 for e in calls if e.tool == "run_command" and not str(e.args.get("command", "")).lstrip().startswith("cd w" + k)),
                setup_first=bool(calls and calls[0].tool == "run_skill_script"), finals=len(finals))
        pc = [e for e in ev if e.kind == "call" and e.author == "picker" and e.peer is not None]
        pick = next((e for e in pc if e.tool == "run_skill_script"), None)
        po = (pick.peer.content or "") if pick else ""
        kind = ("none" if pick is None else "same" if "made the same change" in po else "only" if "Only attempt" in po
                else "finished" if "the other attempt did not finish" in po else "notime" if "no time left" in po
                else "judge" if "changed the code differently" in po else "nopatch" if "Neither attempt" in po else "?")
        choose = [str(e.args.get("command", "")) for e in pc if e.tool == "run_command" and "choose" in str(e.args.get("command", ""))]
        m = re.search(r"attempt (\d)|Attempt (\d)|patch (\d) is in place", po)
        r["pick"] = dict(kind=kind, t=round(pick.t) if pick else None, choose=choose[-1][-1:] if choose else "",
                         which=(m.group(1) or m.group(2) or m.group(3)) if m else "",
                         submit=sum(e.tool == "submit_patch" for e in pc), calls=len(pc))
        rows.append(r)

n = len(rows)
print("%d tasks, resolved %d" % (n, sum(r["ok"] for r in rows)))
kinds = collections.Counter(r["pick"]["kind"] for r in rows)
print("picker: " + ", ".join("%s %d (resolved %d)" % (k, v, sum(r["ok"] for r in rows if r["pick"]["kind"] == k)) for k, v in kinds.most_common()))
ends = collections.Counter(r["a" + k]["end"] for r in rows for k in "12")
print("attempt ends: %s | attempts with a landed edit: %d of %d | time-up refusals in %d attempts" % (
    dict(ends), sum(r["a" + k]["ok"] > 0 for r in rows for k in "12"), 2 * n, sum(r["a" + k]["timeup"] > 0 for r in rows for k in "12")))
print("commands without the cd: refused %d; raw commands not starting with cd wN: %d | edit paths without the folder: %d "
      "(moved into the copy: %d), into the other copy: %d | setup first: %d of %d" % (
          sum(r["a" + k]["nocd"] for r in rows for k in "12"), sum(r["a" + k]["raw"] for r in rows for k in "12"),
          sum(r["a" + k]["noprefix"] for r in rows for k in "12"), sum(r["a" + k]["moved"] for r in rows for k in "12"),
          sum(r["a" + k]["wrongtree"] for r in rows for k in "12"), sum(r["a" + k]["setup_first"] for r in rows for k in "12"), 2 * n))
print("picker started (median) at %ss; tasks with no picker call: %d; no submit: %d; nudges: %d" % (
    sorted([r["pick"]["t"] for r in rows if r["pick"]["t"] is not None] or [0])[len([r for r in rows if r["pick"]["t"] is not None]) // 2],
    sum(r["pick"]["kind"] == "none" for r in rows), sum(r["pick"]["submit"] == 0 for r in rows), sum(r["nudges"] for r in rows)))
print()
for r in rows:
    def a(k):
        x = r["a" + k]
        return "%s@%s e%d/%d c%d%s%s%s" % (x["end"], x["end_t"] if x["end_t"] is not None else "-", x["ok"], x["bad"], x["calls"],
                                           " T" if x["timeup"] else "", " nocd%d" % x["nocd"] if x["nocd"] else "",
                                           " stray%d" % x["noprefix"] if x["noprefix"] else "")
    p = r["pick"]
    print("  %-14s %s %3ds %-12s | 1: %-26s | 2: %-26s | pick %-8s%s at %ss%s" % (
        r["task"], "OK" if r["ok"] else "--", r["dur"], r["err"][:12], a("1"), a("2"), p["kind"],
        " choose " + p["choose"] if p["choose"] else " " + p["which"] if p["which"] else "", p["t"], "" if p["submit"] else " NO SUBMIT"))
