#!/usr/bin/env python3
"""Can an attempt that has just finished judge the other attempt's different patch better than the picker does?
For every graded picker pair with exactly one good patch (results/replay/pairs.json), take the attempt that reviewed
last, with its whole history, and add the other attempt's patch to its review output with the question which one to
keep (command `keep mine` or `keep theirs`). Counts right choices.
usage: replay_crosscheck.py [--port 8003] [--samples 3]"""
import collections, concurrent.futures as cf, glob, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

opt = lambda n, d: type(d)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else d
port, N = opt("--port", 8003), opt("--samples", 3)
pairs = [r for r in json.loads((P / "results/replay/pairs.json").read_text()) if r["ok_chosen"] != r["ok_other"]]
KINDS = collections.Counter()
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "edit_file", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]


def trace(run, task):
    for base in (P / "results" / run, P / "results/bench24" / run):
        for p in list(base.glob("traces/trace_%s.json" % task)) + list(base.glob("groups/*/traces/trace_%s.json" % task)):
            return A.load(p), base
    return None, None


def one(r):
    ev, base = trace(r["run"], r["task"])
    if ev is None:
        return None
    good = r["chosen"] if r["ok_chosen"] else 3 - r["chosen"]           # 1 or 2 = the attempt with the good patch
    last = {}
    for k in "12":
        a = "attempt_" + k
        rev = [e for e in ev if e.kind == "call" and e.author == a and e.peer is not None and e.tool == "run_command"
               and str(e.args.get("command", "")).split("&&")[-1].strip().startswith("review") and "No flags" in (e.peer.content or "")]
        if rev:
            last[k] = rev[-1]
    if not last:
        return None
    k = max(last, key=lambda x: last[x].t)                               # the attempt that finished later judges
    a, other = "attempt_" + k, 3 - int(k)
    e_last = last[k]
    mine = [e for e in ev if e.author == a and e.kind in ("call", "final", "text") and e.t <= e_last.t]
    theirs = "\n".join(l for l in r["patches"][other - 1].splitlines() if not l.startswith(("index ", "diff --git ")))
    add = ("\n\nAnother engineer fixed the same issue differently. Their patch:\n%s\n\n[next: only one patch can be handed in. Compare "
           "theirs with yours against what the issue asks for, then run_command with command cd w%s && keep mine or cd w%s && keep theirs]\n" % (theirs, k, k))

    def fix(e, c):
        if e is not e_last:
            return c
        j = json.loads(c)
        lines = (j.get("stdout") or "").rstrip("\n").split("\n")
        if lines and lines[-1].startswith("["):
            lines = lines[:-1]
        j["stdout"] = "\n".join(lines) + add
        return json.dumps(j)
    sub = base / "submission_snapshot/sub_agents" / ("attempt_%s.md" % k)
    if not sub.exists():
        sub = P / "submissions/v24e_e4b/sub_agents" / ("attempt_%s.md" % k)
    system = 'You are an agent. Your internal name is "%s".\n\n' % a + RP.fill(sub.read_text(), r["task"])
    msgs = RP.messages(None, r["task"], mine, e_last, agent=a, system=system, edit_result=fix)
    got = []
    for _ in range(N):
        x = RP.ask(msgs, port=port, extra={"tools": tools})
        if "--debug" in sys.argv:
            print("RAW", str(x)[:500], "| LAST RESULT TAIL:", str(msgs[-1].get("content"))[-300:], flush=True)
        pick = 0
        for name, args in x.get("calls") or []:
            m = re.search(r"keep\s+(mine|theirs)", str(args.get("command", ""))) if name == "run_command" else None
            if m:
                pick = int(k) if m.group(1) == "mine" else other
                break
        # what it does instead of the keep command: a reply DONE keeps its own patch; an edit moves towards the other one
        if not pick and not x.get("calls") and (x.get("text") or "").strip().strip(".").upper() == "DONE":
            pick = int(k)
            KINDS["replied DONE (keeps its own)"] += 1
        elif not pick and x.get("calls") and x["calls"][0][0] == "edit_file":
            pick = other
            KINDS["edited its own file again (counted as taking theirs)"] += 1
        elif pick:
            KINDS["keep command"] += 1
        else:
            KINDS["other: " + (x["calls"][0][0] if x.get("calls") else "text")] += 1
        got.append(pick)
    return dict(task=r["task"], run=r["run"], judge=int(k), good=good, got=got, live_right=r["ok_chosen"])


if "--debug" in sys.argv:
    pairs = pairs[:3]
with cf.ThreadPoolExecutor(5) as ex:
    res = [x for x in ex.map(one, pairs) if x]
n = sum(len(x["got"]) for x in res)
right = sum(sum(g == x["good"] for g in x["got"]) for x in res)
none = sum(sum(g == 0 for g in x["got"]) for x in res)
mine = sum(sum(g == x["judge"] for g in x["got"]) for x in res)
maj = sum(max(set(x["got"]), key=x["got"].count) == x["good"] for x in res)
print("%d pairs of %d | samples right %d of %d = %.0f%% (no keep call: %d, kept its own: %.0f%%) | majority right %d of %d = %.0f%% | the live picker on the same pairs: %d of %d" % (
    len(res), len(pairs), right, n, 100 * right / n, none, 100 * mine / n, maj, len(res), 100 * maj / len(res), sum(x["live_right"] for x in res), len(res)))
own_good = [x for x in res if x["good"] == x["judge"]]
print("   right when its own patch is the good one: %.0f%% (%d pairs); when the other's is: %.0f%% (%d pairs)" % (
    100 * sum(sum(g == x["good"] for g in x["got"]) for x in own_good) / max(1, 3 * len(own_good)), len(own_good),
    100 * sum(sum(g == x["good"] for g in x["got"]) for x in res if x not in own_good) / max(1, 3 * (len(res) - len(own_good))), len(res) - len(own_good)))
print("   what it did:", dict(KINDS))
