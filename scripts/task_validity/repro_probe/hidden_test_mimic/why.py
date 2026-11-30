import json, re, glob, os, collections
from common import *
M = json.load(open("mimic.json")); D = json.load(open("data.json")); H = M["H"]
C = collections.Counter
SELF = {"NameError", "SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError", "UnboundLocalError"}
for run, dirn in (("v14", "m0"), ("v15", "m3probe")):
    cl = json.load(open("cls_%s.json" % run)); A = M["A"][run]
    R = {}
    for f in glob.glob(P + "/results/repro_probe/%s/out/*.txt" % dirn):
        t = os.path.basename(f)[:-4]; js = {}
        for line in open(f, errors="replace"):
            if line.startswith("JSON "):
                d = json.loads(line[5:]); js[d["copy"]] = d
        R[t] = js
    print("=====", run)
    ek = lambda e: (e or {}).get("type", "exit-nonzero").split(".")[-1] if isinstance(e, dict) else "exit-nonzero"
    for k in ("fail-both-same", "fail-both-differ", "VALID"):
        ts = [t for t in cl if cl[t] == k]
        print(" %s (%d): base error:" % (k, len(ts)), C(ek(R[t]["BASE"]["exc"]) for t in ts).most_common(9))
        if k == "fail-both-differ": print("      gold error:", C(ek(R[t]["GOLD"]["exc"]) for t in ts).most_common(9))
    # one bucket per task: the reason the test is not valid
    why = C(); ex = collections.defaultdict(list)
    for t, k in cl.items():
        b, g = R[t]["BASE"], R[t]["GOLD"]; e = ek(b["exc"]); s = A.get(t, {}).get("style", {})
        if k == "VALID": w = "valid"
        elif k == "pass-both":
            if re.search(r"(?i)exception|traceback|error:", b["out"]) and s.get("swallow"): w = "passes: catches its own error and exits 0"
            elif not b["reach_fn"]: w = "passes: never runs the fixed function"
            elif s.get("asserts", 0) == 0: w = "passes: runs the fixed code, asserts nothing"
            else: w = "passes: runs the fixed code, asserts something already true"
        elif k.startswith("fail-both"):
            if e in SELF or b["verdict"] in ("self-error", "missing-name", "broken"): w = "fails both: mistake in the test (%s)" % ("import/name" if e in ("ImportError", "ModuleNotFoundError", "NameError") else "syntax/other")
            elif not b["reach_fn"]: w = "fails both: never runs the fixed function"
            elif e == "AssertionError": w = "fails both: runs the fixed code, expects something the real fix does not do"
            else: w = "fails both: runs the fixed code, other error (%s)" % e
        else: w = k
        why[w] += 1; ex[w].append(t)
    for w, n in why.most_common(): print("   %3d  %s   e.g. %s" % (n, w, ", ".join(ex[w][:4])))
    json.dump(ex, open("why_%s.json" % run, "w"), indent=1)
