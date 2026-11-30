"""Score signal-bench runs. usage: analyze.py <bench dir> [<bench dir> ...] [--json out.json]
Each <bench dir> comes from build.py + run.sh (out/<task>.txt with a SIGNAL line, res/task_results.jsonl = the
grade of the same patch in the same container run). Per set: S0 (`tests` verdict) and S1 (do those tests run the
changed lines) against resolved, overall and per repo.
  S0 flag  = new_fail (the only S0 verdict that says "your patch is wrong")
  S1 blind = the related tests never run a changed statement (reach none/file/function), or there are no tests
"""
import collections, glob, json, os, sys

args = [a for a in sys.argv[1:] if not a.startswith("--")]
jout = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
if jout in args:
    args.remove(jout)


def load(d):
    res = {}
    rf = os.path.join(d, "res", "task_results.jsonl")
    if os.path.isfile(rf):
        for l in open(rf):
            r = json.loads(l)
            res[r["instance_id"]] = bool(r.get("resolved"))
    rows = {}
    for f in sorted(glob.glob(os.path.join(d, "out", "*.txt"))):
        t = os.path.basename(f)[:-4]
        sig = next((l[7:] for l in open(f, errors="replace") if l.startswith("SIGNAL ")), None)
        s = json.loads(sig) if sig else {"s0": "no_output"}
        if "targets" in s and not s["targets"] and s.get("s0") not in ("no_src_change",):
            s.setdefault("reach", "no_tests")
        s.setdefault("reach", "no_tests" if not s.get("targets") else "no_data")
        s["resolved"] = res.get(t)
        s["repo"] = t.split("_")[0]
        rows[t] = s
    return rows


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else f"{a}/0"


def table(rows, key, title):
    groups = {"resolved": [r for r in rows.values() if r["resolved"]],
              "unresolved": [r for r in rows.values() if r["resolved"] is False]}
    vals = sorted({r[key] for r in rows.values()})
    print(f"  {title:28s}" + "".join(f"{v:>16s}" for v in vals))
    for g, rs in groups.items():
        c = collections.Counter(r[key] for r in rs)
        print(f"    {g + ' (' + str(len(rs)) + ')':26s}" + "".join(f"{c[v]:>16d}" for v in vals))


summary = {}
for d in args:
    rows = load(d)
    name = os.path.basename(os.path.normpath(d))
    n = len(rows)
    resolved = [r for r in rows.values() if r["resolved"]]
    unres = [r for r in rows.values() if r["resolved"] is False]
    print(f"\n=== {name}: {n} patches, resolved {len(resolved)}, unresolved {len(unres)}, "
          f"ungraded {sum(r['resolved'] is None for r in rows.values())}")
    table(rows, "s0", "S0 tests verdict")
    table(rows, "reach", "S1 reach of changed lines")
    flag = lambda r: r["s0"] == "new_fail"
    blind = lambda r: r["reach"] != "line"
    print(f"  S0 flags (new_fail): unresolved {pct(sum(map(flag, unres)), len(unres))}, "
          f"resolved {pct(sum(map(flag, resolved)), len(resolved))}")
    print(f"  S0 says pass on unresolved: {pct(sum(r['s0'] == 'pass' for r in unres), len(unres))}")
    print(f"  S1 blind (changed lines not run): unresolved {pct(sum(map(blind, unres)), len(unres))}, "
          f"resolved {pct(sum(map(blind, resolved)), len(resolved))}")
    pb = [r for r in unres if r["s0"] == "pass"]
    print(f"  of unresolved with S0 pass, S1 blind: {pct(sum(map(blind, pb)), len(pb))}")
    secs = sorted(r.get("total_secs", 0) for r in rows.values())
    if secs:
        print(f"  check time s: median {secs[len(secs) // 2]}, p90 {secs[int(len(secs) * .9)]}, max {secs[-1]}")
    print("  per repo  (n | resolved | S0 new_fail | S0 pass | S1 reach=line | no related tests)")
    for repo in sorted({r["repo"] for r in rows.values()}):
        rs = [r for r in rows.values() if r["repo"] == repo]
        print(f"    {repo:9s} {len(rs):4d} | {sum(bool(r['resolved']) for r in rs):3d} | "
              f"{sum(map(flag, rs)):3d} | {sum(r['s0'] == 'pass' for r in rs):3d} | "
              f"{sum(r['reach'] == 'line' for r in rs):3d} | {sum(r['reach'] == 'no_tests' for r in rs):3d}")
    summary[name] = rows
if jout:
    json.dump(summary, open(jout, "w"), indent=1)
