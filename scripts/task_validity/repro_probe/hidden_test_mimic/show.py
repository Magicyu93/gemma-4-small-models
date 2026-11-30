import json, sys, re, os
from common import *
M = json.load(open("mimic.json"))
run, dirn, t = sys.argv[1], sys.argv[2], sys.argv[3]
task = TASKS[t]
print("#### %s  [%s]" % (t, run)); print("STATEMENT:", task["problem_statement"][:int(sys.argv[4]) if len(sys.argv) > 4 else 500].replace("\n", " | "))
print("--- AGENT TEST"); print(M["A"][run][t]["code"][:1500])
f = P + "/results/repro_probe/%s/out/%s.txt" % (dirn, t)
if os.path.isfile(f):
    for line in open(f, errors="replace"):
        if line.startswith("JSON "):
            d = json.loads(line[5:]); print("--- %s rc=%s exc=%s\n    out: %s" % (d["copy"], d["rc"], str(d.get("exc"))[:300], str(d.get("out", d.get("errs")))[-400:]))
print("--- HIDDEN TEST (added lines, first 45)")
tp = task["test_patch"]
print("\n".join([l for l in tp.splitlines() if l.startswith("+")][:45]))
print("--- GOLD PATCH (first 40 changed lines)")
print("\n".join([l for l in task["patch"].splitlines() if l.startswith(("+", "-"))][:40]))
