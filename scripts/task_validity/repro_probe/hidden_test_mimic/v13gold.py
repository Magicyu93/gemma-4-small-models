"""v13 agent-written pytest tests replayed on the original code and on gold. -> cls_v13.json"""
import json, re, glob, os, collections, statistics as st
from common import *
M = json.load(open("mimic.json")); D = json.load(open("data.json")); H = M["H"]; NAT = M["nature"]; A = M["A"]["v13"]
C = collections.Counter
R = {}
for f in glob.glob(P + "/results/repro_probe/v13_test/work/out/*.txt"):
    t = os.path.basename(f)[:-4]; js = {}
    for line in open(f, errors="replace"):
        if line.startswith("JSON "):
            d = json.loads(line[5:]); js[(d["file"], d["copy"])] = d
    R[t] = js
def ekind(d):
    for e in d["errs"]:
        m = re.match(r"E +((?:\w+\.)*(\w+(?:Error|Exception)))", e)
        if m: return m.group(2)
        if "fixture" in e and "not found" in e: return "fixture-not-found"
        if re.match(r"E +assert\b", e): return "AssertionError"
    if "async def functions are not natively supported" in d["tail"]: return "async-test-unsupported"
    if "no tests ran" in d["last"]: return "no-tests"
    return "other"
def cls(js, which):
    b, g = js.get((which, "BASE")), js.get((which, "GOLD"))
    if not b or not g: return None
    bp = b["rc"] == 0 and "passed" in b["last"]; gp = g["rc"] == 0 and "passed" in g["last"]
    flip = [n for n, s in b["tests"].items() if s != "PASSED" and g["tests"].get(n) == "PASSED"]
    if not bp and gp: return "VALID"
    if bp and gp: return "pass-both"
    if bp and not gp: return "inverted"
    if flip: return "partial: a test flips, another still fails on gold"
    k = ekind(b)
    if not b["tests"] or k in ("SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError", "NameError", "fixture-not-found", "async-test-unsupported", "no-tests"):
        return "fail-both: mistake in the test (%s)" % ("import/name" if k in ("ImportError", "ModuleNotFoundError", "NameError") else "fixture/async/syntax")
    same = b["errs"] == g["errs"]
    return "fail-both: %s, %s" % ("assertion" if k == "AssertionError" else "other error", "same failure on gold" if same else "different failure on gold")
res = {t: r["resolved"] for t, r in D["v13"].items()}
out = {}
for which, label in (("exp", "explorer's final test (what the pipeline hands to the fixer)"), ("fin", "last version in the trace (after any rewrite by the fixer)")):
    cl = {t: cls(js, which) for t, js in R.items()}; cl = {t: k for t, k in cl.items() if k}
    out[which] = cl
    print("=====", label, "| probed", len(cl))
    for k, n in C(cl.values()).most_common():
        ts = [t for t in cl if cl[t] == k]
        print("   %3d  %-62s resolved %d  e.g. %s" % (n, k, sum(res[t] for t in ts), ", ".join(sorted(ts)[:3])))
    if which == "exp":
        def tab(name, key):
            d = collections.defaultdict(C)
            for t in cl: d[key(t)][cl[t] == "VALID"] += 1
            print("  valid by %s:" % name, {k: "%d/%d" % (v[True], v[True] + v[False]) for k, v in sorted(d.items(), key=lambda kv: -sum(kv[1].values()))})
        tab("hidden test failure on original", lambda t: H[t]["fail"] if not H[t]["fail"].startswith("raises") else "raises")
        tab("statement example", lambda t: NAT[t]["example"])
        tab("judge_repro", lambda t: NAT[t]["judge_repro"])
        tab("judge_sufficient", lambda t: NAT[t]["judge_sufficient"])
        tab("repo", lambda t: NAT[t]["repo"])
        for k in ("call_recall", "id_recall", "link_recall", "str_recall"):
            v1 = [A[t][k] for t in cl if cl[t] == "VALID" and A[t][k] is not None]; v0 = [A[t][k] for t in cl if cl[t] != "VALID" and A[t][k] is not None]
            print("  %s mean valid %.2f (n=%d) vs not %.2f (n=%d)" % (k, st.mean(v1) if v1 else -1, len(v1), st.mean(v0) if v0 else -1, len(v0)))
        # in-trace hand-off verdict vs gold class
        x = collections.defaultdict(C)
        for t in cl:
            ev = [e[4].split(" ")[0].strip(":") for e in D["v13"][t]["ev"] if e[3] == "base" and e[1] == "explorer" and not e[4].startswith("not written")]
            x[ev[-1] if ev else "never ran it"][cl[t] == "VALID"] += 1
        print("  explorer's own last verdict -> valid on gold:", {k: "%d/%d" % (v[True], v[True] + v[False]) for k, v in x.items()})
        print("  VALID:", sorted(t for t in cl if cl[t] == "VALID"))
        # per-test level
        nt = fl = 0
        for t, js in R.items():
            b, g = js.get(("exp", "BASE")), js.get(("exp", "GOLD"))
            if not b or not g: continue
            for n, s in b["tests"].items():
                nt += 1; fl += (s != "PASSED" and g["tests"].get(n) == "PASSED")
        print("  test functions: %d collected, %d fail on original and pass on gold" % (nt, fl))
json.dump(out, open("cls_v13.json", "w"), indent=1)
