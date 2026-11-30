#!/usr/bin/env python3
"""Replay the coder's response after it sent a helper command as a tool call (`call:view FILE A B`, which the harness
cannot parse: generic "token limit" nudge, the SequentialAgent restarts, setup.py is rerun and prints its saved
result). Does the coder send a valid call next, with the setup output as it was or with a corrective closing line?
usage: replay_malformed.py <run> [--line "text"] [--n 80] [--port 8003] [--temp 0.2] [--per-task 4]
"""
import argparse, collections, glob, json, random, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run"); ap.add_argument("--line", default=""); ap.add_argument("--n", type=int, default=80)
ap.add_argument("--port", type=int, default=8003); ap.add_argument("--temp", type=float, default=0.2)
ap.add_argument("--per-task", type=int, default=4); ap.add_argument("--first-only", action="store_true")
ap.add_argument("--no-restart", action="store_true", help="history ends at the nudge, as for a single agent")
ap.add_argument("--short-rerun", default="", help="replace the rerun's whole output by this one line")
args = ap.parse_args()
points = []
for p in sorted(glob.glob(str(P / "results" / args.run / "traces/trace_*.json"))):
    task = Path(p).name[6:-5]
    ev = A.load(p)
    mine = []
    for i, e in enumerate(ev):
        if e.kind == "nudge" and "token limit" in e.content and ev[i - 1].author == "coder" \
                and (ev[i - 1].content or "").startswith("<|tool_call>call:"):
            j = i + 1
            while j < len(ev) and ev[j].author != "coder":
                j += 1
            if j < len(ev) and j > i + 1:
                rerun = [m for m in ev[i + 1:j] if m.kind == "result" and "All installed" in (m.content or "")]
                if rerun:
                    mine.append((task, ev, ev[i] if args.no_restart else ev[j - 1], rerun[-1], i))
    random.seed(3); random.shuffle(mine)
    points += mine[:1] if args.first_only else mine[:args.per_task]
random.seed(5); random.shuffle(points)
points = points[:args.n]


def run(x):
    task, ev, upto, rerun, i = x

    def other(e, content):
        if args.short_rerun and e is rerun:
            j = json.loads(content)
            j["stdout"] = args.short_rerun + "\n"
            return json.dumps(j)
        if args.line and e is rerun:
            j = json.loads(content)
            j["stdout"] = j["stdout"].rstrip("\n") + "\n" + args.line + "\n"
            return json.dumps(j)
        return content
    msgs = RP.messages(args.run, task, ev, upto, other_result=other)
    r = RP.ask(msgs, port=args.port, temperature=args.temp)
    if r.get("err"):
        return "error"
    if r["calls"]:
        name, a = r["calls"][0]
        return "valid call: " + ((str(a.get("command", "")).split() or ["?"])[0] if name == "run_command" else name)
    return "malformed again" if "<|tool_call>" in r["text"] or "call:" in r["text"][:40] else "text only"


res = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for c in ex.map(run, points):
        res[c] += 1
n = sum(res.values())
print("run %s | %d decisions from %d tasks | temp %s | closing line: %s" % (args.run, n, len({x[0] for x in points}), args.temp, "NO RESTART CONTEXT" if args.no_restart else args.short_rerun or args.line or "(none, as in the run)"))
valid = sum(v for k, v in res.items() if k.startswith("valid"))
print("   valid call %d (%.0f%%) | %s" % (valid, 100 * valid / max(n, 1), res.most_common()))
