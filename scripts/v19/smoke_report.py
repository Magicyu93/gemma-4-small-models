#!/usr/bin/env python3
"""v19 mechanics from a run's traces: per task, did the coder run the statement's example with `repro` (as given?
before its first edit?), what `repro` answered, did it run it again after editing, and did a task WITHOUT an example
write a script anyway.

usage: smoke_report.py results/<run> [--all]     (--all: every task, default: example tasks + anything unusual)
"""
import csv
import json
import re
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402
import repro as R  # noqa: E402

run = Path(sys.argv[1])
show_all = "--all" in sys.argv
nature = {r["task"]: r for r in csv.DictReader(open(P / "task_lists/task_nature.csv"))}
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P / "competition_data/tasks.jsonl")}
resolved = {}
for f in [run / "task_results.jsonl"]:
    if f.exists():
        for l in f.read_text().splitlines():
            if l.strip():
                j = json.loads(l)
                resolved[j["instance_id"]] = bool(j.get("resolved"))
OWN = re.compile(r"(cat|tee)\s*>+\s*\S+\.py|python3?\s+(-c\b|-\s|-$|/tmp/\S+\.py)|<<\s*['\"]?\w+")


def result_head(e):
    out = e.peer.result_json().get("stdout", "") if e.peer else ""
    m = re.search(r"=== The issue's example on the unchanged code: ([^\n]*)", out)
    w = re.search(r"=== WITH YOUR CHANGE: ([^\n]*)|(With your change it still runs[^\n]*)", out)
    if "No example saved" in out:
        return "no example saved", ""
    return (m.group(1)[:70] if m else out.strip().split("\n")[0][:70]), ((w.group(1) or w.group(2))[:60] if w else "")


rows = []
for t in sorted(p.name[6:-5] for p in (run / "traces").glob("trace_*.json")):
    ev = A.load(run / "traces" / f"trace_{t}.json")
    calls = [e for e in ev if e.kind == "call"]
    coder = [e for e in calls if e.author == "coder"]
    kind = nature.get(t, {}).get("ex_kind", "?")
    ex = R.example(tasks[t]) if t in tasks else None
    edits = [e for e in coder if e.tool == "edit_file"]
    first_edit = edits[0].t if edits else None
    rep = [e for e in coder if e.tool == "run_command" and re.match(r"\s*repro\b", e.command)]
    saves = [e for e in rep if "<<" in e.command.split("\n", 1)[0]]
    sim = max([R.similarity(ex, e.command)[0] for e in saves] or [0]) if ex and kind != "none" else None
    own = [e for e in coder if e.tool == "run_command" and OWN.search(e.command)
           and not re.match(r"\s*repro\b", e.command)]
    first = coder[0] if coder else None
    first_txt = (first.command or first.tool).strip().split("\n")[0][:28] if first else "(coder never ran)"
    when = ""
    if saves:
        when = "first call" if first is saves[0] else "before 1st edit" if first_edit is None or saves[0].t < first_edit \
            else "after 1st edit"
    head, _ = result_head(saves[0]) if saves else ("", "")
    after = [e for e in rep if first_edit is not None and e.t > first_edit]
    again = result_head(after[-1])[1] if after else ""
    rows.append(dict(task=t, kind=kind, pre=len([e for e in calls if coder and e.author != "coder" and e.t < coder[0].t]),
                     start=round(coder[0].t) if coder else None, first=first_txt, when=when, sim=sim, n=len(rep),
                     saves=len(saves), head=head, again=again, own=len(own), ok=resolved.get(t),
                     end=round(max(e.t for e in ev))))

for k, title in (("runnable", "runnable example in the statement"), ("partial", "snippet only"), ("none", "no example")):
    rs = [r for r in rows if r["kind"] == k]
    if not rs:
        continue
    ran = [r for r in rs if r["saves"]]
    given = [r for r in rs if (r["sim"] or 0) >= R.SAME_MIN]
    print("\n== %s: %d tasks | ran repro with code: %d | as given: %d (first call %d, before the first edit %d) | "
          "own scripts outside repro: %d tasks | resolved %d"
          % (title, len(rs), len(ran), len(given), sum(1 for r in given if r["when"] == "first call"),
             sum(1 for r in given if r["when"] in ("first call", "before 1st edit")),
             sum(1 for r in rs if r["own"]), sum(1 for r in rs if r["ok"])))
    if k == "none" and not show_all:
        rs = [r for r in rs if r["saves"] or r["own"] or r["n"]]
        if rs:
            print("   tasks without an example that wrote or ran code of their own:")
    for r in rs:
        print("  %-14s %s pre %2d start %3ss | first: %-28s | repro x%d %-15s sim %-4s | %-50s | again: %-40s | own %d | end %ss"
              % (r["task"], "OK " if r["ok"] else "-- ", r["pre"], r["start"], r["first"], r["n"], r["when"],
                 "" if r["sim"] is None else r["sim"], r["head"], r["again"], r["own"], r["end"]))
print("\ncoder started in %d of %d tasks; first-agent calls before the coder: median %d, max %d; ended >= 470 s: %d"
      % (sum(1 for r in rows if r["start"] is not None), len(rows), sorted(r["pre"] for r in rows)[len(rows) // 2],
         max(r["pre"] for r in rows), sum(1 for r in rows if r["end"] >= 470)))
