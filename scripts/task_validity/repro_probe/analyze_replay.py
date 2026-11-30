"""Score a check replay (build_check_replay.py). usage: analyze_replay.py <work dir> <gold|agent> [<run results dir>]
gold: how often each check FAILs a correct (gold) patch, among tasks whose gold patch the grader resolves
      (task_lists/gradeable_correct_deps.txt). agent: PASS precision / recall against the run's resolved."""
import collections, glob, json, os, re, sys
P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
W, mode = sys.argv[1], sys.argv[2]
res = sys.argv[3] if len(sys.argv) > 3 else None
gradeable = set(open(P + "/task_lists/gradeable_correct_deps.txt").read().split())
resolved = {}
if res:
    resolved = {json.loads(l)["instance_id"]: json.loads(l)["resolved"] for l in open(res + "/task_results.jsonl")}
rows = {}
for f in glob.glob(W + "/out/*.txt"):
    t = os.path.basename(f)[:-4]
    txt = open(f).read()
    parts = dict(re.findall(r"#### (OLD|NEW)\n(.*?)(?=#### |\Z)", txt, re.S))
    v = {}
    for k in ("OLD", "NEW"):
        m = re.search(r"CHECK RESULT: (\w+)(?: \((verified|not verified))?", parts.get(k, ""))
        v[k] = (m.group(1) + ("+" + m.group(2) if m.group(2) else "")) if m else "none"
    rows[t] = v
print("tasks:", len(rows))
for k in ("OLD", "NEW"):
    print(k, dict(collections.Counter(r[k] for r in rows.values())))
if mode == "gold":
    g = {t: r for t, r in rows.items() if t in gradeable}
    for k in ("OLD", "NEW"):
        fails = sorted(t for t, r in g.items() if not r[k].startswith("PASS"))
        print("%s: FAIL on correct gold patch %d / %d gradeable: %s" % (k, len(fails), len(g), " ".join(fails[:30])))
else:
    for k in ("OLD", "NEW"):
        p = [t for t, r in rows.items() if r[k].startswith("PASS")]
        print("%s: PASS %d -> resolved %d | resolved caught %d / %d" % (k, len(p), sum(resolved.get(t, False) for t in p),
              sum(1 for t in p if resolved.get(t)), sum(resolved.values())))
    v = [t for t, r in rows.items() if r["NEW"] == "PASS+verified"]
    print("NEW verified PASS: %d -> resolved %d" % (len(v), sum(resolved.get(t, False) for t in v)))
    changed = [(t, r["OLD"], r["NEW"], resolved.get(t)) for t, r in rows.items() if r["OLD"].split("+")[0] != r["NEW"].split("+")[0]]
    print("verdict changed:", len(changed)); [print("  ", c) for c in sorted(changed)[:40]]
