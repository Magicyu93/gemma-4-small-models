"""S2 probe diff: does an archived repro's output change between the original code and a patch?
usage: analyze_s2.py <probe work dir, gold patches> <probe work dir, agent patches>
(both from repro_probe/build.py [+ --patches <run>] and repro_probe/run_probe.sh; the agent dir's res/ grades the
agent patch.) A probe "differs" when exit code, exception signature or normalized stdout differ (repro_probe's
'sensitive'). Flag = the agent patch leaves the probe output unchanged ("your patch changed nothing here").
"""
import collections, glob, json, os, sys


def rows(w):
    out = {}
    for f in sorted(glob.glob(os.path.join(w, "out/*.txt"))):
        t = os.path.basename(f)[:-4]
        js = {}
        for line in open(f, errors="replace"):
            if line.startswith("JSON "):
                d = json.loads(line[5:])
                js[d["copy"]] = d
        if "BASE" in js and "GOLD" in js:
            b, g = js["BASE"], js["GOLD"]
            out[t] = {"differs": (b["rc"] != g["rc"]) or (b["sig"] != g["sig"]) or (b["out"] != g["out"]),
                      "reach_fn": b["reach_fn"], "base_verdict": b["verdict"]}
        else:
            out[t] = None
    return out


def resolved(w):
    f = os.path.join(w, "res", "task_results.jsonl")
    return {json.loads(l)["instance_id"]: bool(json.loads(l).get("resolved")) for l in open(f)} if os.path.isfile(f) else {}


def pct(a, b):
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else f"{a}/0"


gw, aw = sys.argv[1:3]
G, A, R = rows(gw), rows(aw), resolved(aw)
both = [t for t in A if A[t] and G.get(t)]
print(f"probes that ran: gold {sum(v is not None for v in G.values())}, agent {sum(v is not None for v in A.values())}, both {len(both)}")
print(f"sensitive to gold (base != gold): {pct(sum(G[t]['differs'] for t in G if G[t]), sum(1 for t in G if G[t]))}")
for name, sel in (("all probes", both), ("probes sensitive to gold", [t for t in both if G[t]["differs"]]),
                  ("probes reaching a gold function", [t for t in both if G[t]["reach_fn"]])):
    un = [t for t in sel if R.get(t) is False]
    ok = [t for t in sel if R.get(t)]
    print(f"\n{name}: {len(sel)} tasks ({len(ok)} resolved, {len(un)} unresolved)")
    print(f"  flag (agent patch leaves output unchanged): unresolved {pct(sum(not A[t]['differs'] for t in un), len(un))}, "
          f"resolved {pct(sum(not A[t]['differs'] for t in ok), len(ok))}")
print("\nper repo (sensitive-to-gold probes): n | flagged unresolved | flagged resolved")
sens = [t for t in both if G[t]["differs"]]
for repo in sorted({t.split("_")[0] for t in sens}):
    s = [t for t in sens if t.startswith(repo + "_")]
    print(f"  {repo:9s} {len(s):3d} | {sum(R.get(t) is False and not A[t]['differs'] for t in s):3d} | "
          f"{sum(bool(R.get(t)) and not A[t]['differs'] for t in s):3d}")
