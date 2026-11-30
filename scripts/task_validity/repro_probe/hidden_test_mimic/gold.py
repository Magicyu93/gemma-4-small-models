"""Gold replay classes for v14 (m0) and v15 (m3probe), crossed with hidden-test nature and similarity."""
import json, re, glob, os, collections, statistics as st
from common import *
M = json.load(open("mimic.json")); D = json.load(open("data.json")); H = M["H"]; NAT = M["nature"]
C = collections.Counter
def load(dirn):
    rows = {}
    for f in glob.glob(P + "/results/repro_probe/%s/out/*.txt" % dirn):
        t = os.path.basename(f)[:-4]; js = {}
        for line in open(f, errors="replace"):
            if line.startswith("JSON "):
                d = json.loads(line[5:]); js[d["copy"]] = d
        if "BASE" in js and "GOLD" in js: rows[t] = js
    return rows
def exc_kind(e):
    if not e: return "none"
    k = re.split(r"[:( ]", str(e).strip())[0].split(".")[-1]
    return k
def cls(js):
    b, g = js["BASE"], js["GOLD"]
    bf, gf = b["rc"] != 0, g["rc"] != 0
    if b["verdict"] == "reproduced" and not gf: return "VALID"
    if not bf and not gf: return "pass-both"
    if bf and gf:
        same = (b["sig"] == g["sig"]) and b["out"] == g["out"]
        return "fail-both-same" if same else "fail-both-differ"
    if bf and not gf: return "fail-base(self-error)-pass-gold"
    return "inverted"
for run, dirn in (("v14", "m0"), ("v15", "m3probe")):
    R = load(dirn); res = {t: r["resolved"] for t, r in D[run].items()}
    cl = {t: cls(js) for t, js in R.items()}
    print("=====", run, "probed", len(R), C(cl.values()).most_common())
    print(" resolved by class:", {k: "%d/%d" % (sum(res[t] for t in cl if cl[t] == k), v) for k, v in C(cl.values()).items()})
    # base error kinds in fail-both
    for k in ("fail-both-same", "fail-both-differ", "VALID"):
        print("  %s: base exc:" % k, C(exc_kind(R[t]["BASE"]["exc"]) for t in cl if cl[t] == k).most_common(8))
    print("  fail-both-differ gold exc:", C(exc_kind(R[t]["GOLD"]["exc"]) for t in cl if cl[t] == "fail-both-differ").most_common(8))
    print("  base verdicts:", C(js["BASE"]["verdict"] for js in R.values()).most_common())
    # reach vs class
    print("  reach_fn by class:", {k: "%d/%d" % (sum(R[t]["BASE"]["reach_fn"] for t in cl if cl[t] == k), v) for k, v in C(cl.values()).items()})
    # pass-both: swallow?
    A = M["A"][run]
    pb = [t for t in cl if cl[t] == "pass-both" and t in A]
    print("  pass-both (%d): swallows exceptions %d, no assert %d, exit1 %d ; printed EXCEPTION/Error in output %d" % (
        len(pb), sum(A[t]["style"]["swallow"] for t in pb), sum(A[t]["style"]["asserts"] == 0 for t in pb), sum(A[t]["style"]["exit1"] for t in pb),
        sum(bool(re.search(r"(?i)exception|error|traceback|fail", R[t]["BASE"]["out"])) for t in pb)))
    # by hidden fail kind and task nature
    def tab(name, key):
        d = collections.defaultdict(C)
        for t in cl: d[key(t)][cl[t] == "VALID"] += 1
        print("  valid by %s:" % name, {k: "%d/%d" % (v[True], v[True] + v[False]) for k, v in sorted(d.items(), key=lambda kv: -sum(kv[1].values()))})
    hk = lambda t: H[t]["fail"] if not H[t]["fail"].startswith("raises") else "raises"
    tab("hidden test failure on original", hk)
    tab("statement example", lambda t: NAT[t]["example"])
    tab("judge_sufficient", lambda t: NAT[t]["judge_sufficient"])
    tab("judge_repro", lambda t: NAT[t]["judge_repro"])
    tab("kind", lambda t: NAT[t]["kind"])
    tab("repo", lambda t: NAT[t]["repo"])
    # similarity valid vs not
    for k in ("call_recall", "id_recall", "link_recall", "str_recall"):
        v1 = [A[t][k] for t in cl if cl[t] == "VALID" and t in A and A[t][k] is not None]
        v0 = [A[t][k] for t in cl if cl[t] != "VALID" and t in A and A[t][k] is not None]
        print("  %s mean valid %.2f (n=%d) vs not %.2f (n=%d)" % (k, st.mean(v1) if v1 else -1, len(v1), st.mean(v0), len(v0)))
    json.dump(cl, open("cls_%s.json" % run, "w"))
    print("  VALID tasks:", sorted(t for t in cl if cl[t] == "VALID"))
