#!/usr/bin/env python3
"""For the v24 tasks where the picker had to choose between two different patches: was each candidate a known-good
patch (equal, by changed lines, to a patch that resolved the task in an earlier run)?   usage: judge_report.py <run dir> ..."""
import collections, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

def key(diff):
    k, f = [], ""
    for l in diff.splitlines():
        if l.startswith("+++ "):
            f = l[4:].split("/", 1)[-1]
        elif (l.startswith("+") and not l.startswith("+++")) or (l.startswith("-") and not l.startswith("---")):
            if l[1:].strip():
                k.append((f, l[0], l[1:].strip()))
    return tuple(sorted(k))

good, bad = collections.defaultdict(set), collections.defaultdict(set)
for f in list((P / "results").glob("*/task_results.jsonl")) + list((P / "results/bench24").glob("*/task_results.jsonl")):
    for l in f.read_text().splitlines():
        if l.strip():
            j = json.loads(l)
            p = f.parent / "patches" / (j["instance_id"] + ".patch")
            if p.exists() and p.read_text().strip():
                (good if j.get("resolved") else bad)[j["instance_id"]].add(key(p.read_text()))
tot = collections.Counter()
for d in sys.argv[1:]:
    d = Path(d)
    res = {}
    for f in [d / "task_results.jsonl"] + sorted(d.glob("groups/*/task_results.jsonl")):
        if f.exists():
            for l in f.read_text().splitlines():
                if l.strip():
                    j = json.loads(l); res[j["instance_id"]] = bool(j.get("resolved"))
    for p in sorted(list(d.glob("traces/trace_*.json")) + list(d.glob("groups/*/traces/trace_*.json"))):
        t = p.name[6:-5]
        ev = A.load(p)
        pc = [e for e in ev if e.kind == "call" and e.author == "picker" and e.peer is not None]
        pick = next((e for e in pc if e.tool == "run_skill_script"), None)
        if pick is None:
            continue
        try:
            out = json.loads(pick.peer.content).get("stdout", "")
        except Exception:
            out = pick.peer.content or ""
        if "changed the code differently" not in out:
            continue
        m = re.search(r"=== Patch 1 ===\n(.*?)\n=== Patch 2 ===\n(.*?)\n\n?\[next", out, re.S)
        if not m:
            continue
        ch = [str(e.args.get("command", "")) for e in pc if e.tool == "run_command" and "choose" in str(e.args.get("command", ""))]
        chosen = ch[-1].strip()[-1] if ch else "?"
        lab = []
        for i in (1, 2):
            k = key(m.group(i))
            lab.append("good" if k in good[t] else "bad" if k in bad[t] else "new")
        verdict = ("right" if res.get(t) and "good" in lab or res.get(t) else
                   "WRONG PICK" if lab[2 - int(chosen)] == "good" and chosen in "12" else "both not good" if "good" not in lab else "?") if chosen in "12" else "no choose"
        tot[verdict] += 1
        print("  %-14s %s | patch 1 %-4s patch 2 %-4s | chose %s | %s" % (t, "OK" if res.get(t) else "--", lab[0], lab[1], chosen, verdict))
print(dict(tot))
