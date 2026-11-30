#!/usr/bin/env python3
"""Localization funnel per attempt of two-attempt runs: first search lists a gold file, a gold file is viewed, the gold
lines are viewed, an edit is aimed at a gold file, a landed edit is near the gold lines; plus score and search size.
usage: funnel.py <run name> ..."""
import collections, json, re, statistics as S, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402
valid = set((P / "task_lists/gradeable_correct_deps.txt").read_text().split())
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P / "competition_data/tasks.jsonl")}


def gold_hunks(t):
    out, f = collections.defaultdict(list), None
    for l in tasks[t]["patch"].splitlines():
        if l.startswith("+++ b/"):
            f = l[6:]
        m = re.match(r"@@ -(\d+)(?:,(\d+))? \+", l)
        if m and f and not re.search(r"(^|/)tests?/|(^|/)test_", f):
            a, n = int(m.group(1)), int(m.group(2) or 1)
            out[f].append((a, a + max(n, 1) - 1))
    return out


KEYS = ["first search lists a gold file", "any search lists a gold file", "gold file listed only in the extra file line", "viewed a gold file",
        "viewed the gold lines", "edit aimed at a gold file", "landed edit near the gold lines"]
print("%-26s %5s %5s | " % ("run", "v112", "dur") + " | ".join(k[:22] for k in KEYS) + " | search chars")
for run in sys.argv[1:]:
    d = P / "results" / run
    res = {}
    for f in sorted(d.glob("groups/*/task_results.jsonl")):
        for l in f.read_text().splitlines():
            if l.strip():
                j = json.loads(l)
                res[j["instance_id"]] = j
    c, sizes = collections.Counter(), []
    for p in d.glob("groups/*/traces/trace_*.json"):
        t = p.name[6:-5]
        gh = gold_hunks(t) if t in valid else None
        if not gh:
            continue
        ev = A.load(p)
        for a in ("attempt_1", "attempt_2"):
            calls = [e for e in ev if e.kind == "call" and e.author == a and e.peer is not None]
            c["attempts"] += 1
            fl = al = extra = vf = vr = ef = er = False
            n_search = 0
            for e in calls:
                if e.tool == "run_command":
                    cmd = str(e.args.get("command", "")).split("&&")[-1].strip()
                    out = e.peer.result_json().get("stdout") or ""
                    if cmd.startswith("search "):
                        n_search += 1
                        sizes.append(len(out))
                        hit = any(g in out for g in gh)
                        main = out.split("\nOther files that match")[0]
                        if hit:
                            al = True
                            if n_search == 1:
                                fl = True
                            if not any(g in main for g in gh):
                                extra = True
                    m = re.match(r"view\s+(\S+)", cmd)
                    if m:
                        f = re.sub(r"^(\./)?w[12]/", "", m.group(1))
                        if f in gh:
                            vf = True
                            mm = re.search(r"lines (\d+)-(\d+) of", out)
                            if mm and any(int(mm.group(1)) <= hb + 3 and int(mm.group(2)) >= ha - 3 for ha, hb in gh[f]):
                                vr = True
                elif e.tool == "edit_file":
                    f = re.sub(r"^(\./)?(/workspace/)?w[12]/", "", str(e.args.get("filepath", "")))
                    if f in gh:
                        ef = True
                        rj = e.peer.result_json()
                        if rj.get("status") == "ok":
                            for mm in re.finditer(r"@@ -(\d+)(?:,(\d+))? \+", str(rj.get("diff") or "")):
                                s0 = int(mm.group(1))
                                if any(s0 <= hb + 15 and s0 + int(mm.group(2) or 1) >= ha - 15 for ha, hb in gh[f]):
                                    er = True
            for k, v in zip(KEYS, (fl, al, extra, vf, vr, ef, er)):
                c[k] += v
    n = c["attempts"] or 1
    du = [r.get("duration_seconds") or 0 for r in res.values()]
    print("%-26s %5d %5.0f | " % (run[:26], sum(bool(r.get("resolved")) for t, r in res.items() if t in valid), S.mean(du) if du else 0)
          + " | ".join("%21.0f%%" % (100 * c[k] / n) for k in KEYS) + " | %5.0f" % (S.mean(sizes) if sizes else 0))
