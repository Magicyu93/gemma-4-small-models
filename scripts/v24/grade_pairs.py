#!/usr/bin/env python3
"""Ground truth for the picker: in the two-attempt runs, for every valid task where the picker was shown two different
patches, grade the patch it did NOT choose with the real grader (probe mode, no model), so both candidates of each
pair have a known outcome. Writes results/replay/pairs.json (one record per pair).

usage: grade_pairs.py collect <run dir> ...     -> <out>/<run>/patches/<task>.patch (the other patch) + pairs_todo.json
       grade_pairs.py merge                     -> results/replay/pairs.json from the graded folders
(between the two: run_folders.py --mode probe per run folder; grade_pairs.sh does all three steps)
"""
import json
import re
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

OUT = P / "results/replay/pairs"
valid = set((P / "task_lists/gradeable_correct_deps.txt").read_text().split())


def results(d):
    res = {}
    for f in [d / "task_results.jsonl"] + sorted(d.glob("groups/*/task_results.jsonl")):
        if f.exists():
            for l in f.read_text().splitlines():
                if l.strip():
                    j = json.loads(l)
                    res[j["instance_id"]] = j
    return res


def collect(dirs):
    todo = []
    for d in dirs:
        d = Path(d)
        res = results(d)
        name = d.name
        traces = {p.name[6:-5]: p for p in list(d.glob("traces/trace_*.json")) + list(d.glob("groups/*/traces/trace_*.json"))}
        n = 0
        for t, p in sorted(traces.items()):
            if t not in valid or t not in res or res[t].get("error"):
                continue
            ev = A.load(p)
            pc = [e for e in ev if e.kind == "call" and e.author == "picker" and e.peer is not None]
            pick = next((e for e in pc if e.tool == "run_skill_script"), None)
            if pick is None:
                continue
            out = pick.peer.result_json().get("stdout") or ""
            m = re.search(r"=== Patch 1 ===\n(.*?)\n=== Patch 2 ===\n(.*?)\n\[next:", out, re.S)
            if not m or "=== Patch 3 ===" in out or "more lines)" in out:
                continue
            chosen = None
            for e in pc:
                mm = re.search(r"Patch (\d) is in place", e.peer.content or "") if e.tool == "run_command" else None
                if mm:
                    chosen = int(mm.group(1))
            if chosen not in (1, 2) or not any(e.tool == "submit_patch" for e in pc):
                continue
            patches = [m.group(1).strip("\n") + "\n", m.group(2).strip("\n") + "\n"]
            # attempt behind each shown patch: the pick output does not say, so keep only the texts
            (OUT / name / "patches").mkdir(parents=True, exist_ok=True)
            (OUT / name / "patches" / (t + ".patch")).write_text(patches[2 - chosen])
            todo.append(dict(run=name, task=t, chosen=chosen, ok_chosen=bool(res[t].get("resolved")), patches=patches))
            n += 1
        print("%-28s %d pairs" % (name, n))
    old = json.loads((OUT / "pairs_todo.json").read_text()) if (OUT / "pairs_todo.json").exists() else []
    keep = [r for r in old if r["run"] not in {x["run"] for x in todo}]
    (OUT / "pairs_todo.json").write_text(json.dumps(keep + todo, indent=1))


def merge():
    todo = json.loads((OUT / "pairs_todo.json").read_text())
    done = []
    for r in todo:
        res = results(OUT / r["run"] / "res")
        j = res.get(r["task"])
        if j is None or j.get("error"):
            continue
        done.append(dict(r, ok_other=bool(j.get("resolved"))))
    (P / "results/replay/pairs.json").write_text(json.dumps(done, indent=1))
    kinds = {"both": 0, "neither": 0, "right pick": 0, "WRONG pick": 0}
    for r in done:
        kinds["both" if r["ok_chosen"] and r["ok_other"] else "neither" if not (r["ok_chosen"] or r["ok_other"])
              else "right pick" if r["ok_chosen"] else "WRONG pick"] += 1
    print("%d of %d pairs graded: %s" % (len(done), len(todo), kinds))
    for run in sorted({r["run"] for r in done}):
        rr = [r for r in done if r["run"] == run]
        print("  %-28s pairs %2d | both good %d | one good: picked it %d, missed it %d (%s)" % (
            run, len(rr), sum(r["ok_chosen"] and r["ok_other"] for r in rr), sum(r["ok_chosen"] and not r["ok_other"] for r in rr),
            sum(r["ok_other"] and not r["ok_chosen"] for r in rr), " ".join(r["task"] for r in rr if r["ok_other"] and not r["ok_chosen"])))


if sys.argv[1] == "collect":
    collect(sys.argv[2:])
else:
    merge()
