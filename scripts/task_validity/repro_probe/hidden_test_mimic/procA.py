import json, re, collections, statistics as st
D = json.load(open("data.json"))
C = collections.Counter
def cls_base(txt):
    t = txt.lower()
    if t.startswith("fails"): return "FAILS"
    if t.startswith("passes") or "it passes" in t: return "PASSES"
    if t.startswith("broken") or "does not compile" in t or "cannot be loaded" in t: return "BROKEN"
    if t.startswith("not written") or t.startswith("missing") or t.startswith("no /tmp"): return "NONE"
    if "not used as a gate" in t: return "UNTRUSTED:" + t.split("gate:")[1].strip()[:28]
    return "OTHER:" + txt[:30]
for run, rows in D.items():
    print("=====", run)
    author = {"v12s2": "test_writer", "v13": "explorer", "v14": "planner", "v15": "planner", "v15r2": "planner"}[run]
    # hand-off status = last base/trace event of the author; else first executor check
    hand = C(); first_exec = C(); execrw = 0; tw = []; cw = []; share = []
    xt = collections.defaultdict(C)
    for t, r in rows.items():
        evA = [e for e in r["ev"] if e[1] == author and e[3] in ("base", "trace")]
        evX = [e for e in r["ev"] if e[3] == "check"]
        h = None
        if evA:
            e = evA[-1]; h = cls_base(e[4]) if e[3] == "base" else ("TRACE:" + e[5][:36])
        hand[h or "no author verdict"] += 1
        fx = cls_base(evX[0][4]) if evX else "no check ran"
        first_exec[fx] += 1
        if any(w[1] not in (author,) for w in r["writes"]): execrw += 1
        if author in r["tmax"]:
            tw.append(r["tmax"][author] - r["tmin"].get(author, 0)); cw.append(r["calls"].get(author, 0))
        # last check event with patch verdict
        wp = [e for e in evX if len(e) > 6 and e[6]]
        last = wp[-1] if wp else None
        if last:
            b = cls_base(last[4]); p = "PASS" if last[6].lower().startswith("passes") else ("SAME" if "same result" in last[6] else "FAIL")
            xt[(b, p)][r["resolved"]] += 1
        else:
            xt[("-", "no patch verdict")][r["resolved"]] += 1
        r["_fx"] = fx
    print(" hand-off verdict (author's last):", hand.most_common())
    print(" first executor check, test on base:", first_exec.most_common())
    print(" tasks where a later agent rewrote the test:", execrw)
    if tw: print(" %s: wall time median %.0fs p75 %.0fs | calls median %s" % (author, st.median(tw), sorted(tw)[int(len(tw)*.75)], st.median(cw)))
    print(" last check with a patch verdict: (base, with patch) -> unresolved / resolved")
    for k, v in sorted(xt.items(), key=lambda kv: -sum(kv[1].values())): print("    %-55s %3d / %3d" % (k, v[False], v[True]))
    # resolved by first-exec status
    rr = collections.defaultdict(C)
    for r in rows.values(): rr[r["_fx"]][r["resolved"]] += 1
    print(" resolved by test status at first check:", {k: "%d/%d" % (v[True], v[True] + v[False]) for k, v in rr.items()})
