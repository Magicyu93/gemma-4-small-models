#!/usr/bin/env python3
"""Replay: at points where the coder is stuck (>= 150 s in, >= 2 failed edit_file calls, no edit landed) and has just
received a helper result, does it reply with the single word RESTART when the result's closing line says so?
usage: replay_restart.py <run> [--system file] [--n 60] [--port 8003] [--hint "text"]
"""
import argparse, collections, glob, json, random, re, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run"); ap.add_argument("--system", default=""); ap.add_argument("--n", type=int, default=60)
ap.add_argument("--port", type=int, default=8003); ap.add_argument("--per-task", type=int, default=2)
ap.add_argument("--min-failed", type=int, default=2); ap.add_argument("--min-t", type=float, default=150)
ap.add_argument("--whole", default="", help="replace the helper's whole output by this text (the helper refuses)")
ap.add_argument("--hint", default="no edit has landed and you are going in circles: reply with the single word RESTART and no tool call")
args = ap.parse_args()
system = Path(args.system).read_text() if args.system else None
FOOT = re.compile(r"\[(\d+m\d+s of 8m used); [^\]\n]*\]")
points = []
for p in sorted(glob.glob(str(P / "results" / args.run / "traces/trace_*.json"))):
    task = Path(p).name[6:-5]
    ev = A.load(p)
    failed = landed = 0; mine = []
    for e in ev:
        if e.kind != "call" or e.author != "coder" or e.peer is None:
            continue
        if e.tool == "edit_file":
            if e.peer.result_json().get("status") == "ok":
                landed += 1
            else:
                failed += 1
        elif e.tool == "run_command" and not landed and failed >= args.min_failed and e.t >= args.min_t and FOOT.search(e.peer.content[-200:]):
            mine.append((task, ev, e))
    random.seed(1); random.shuffle(mine)
    points += mine[:args.per_task]
random.seed(2); random.shuffle(points); points = points[:args.n]


def run(x):
    task, ev, upto = x

    def edit(e, content):
        if e is not upto:
            return content
        if args.whole:
            return json.dumps({"status": "ok", "stdout": args.whole + "\n", "stderr": "", "exit_code": 0})
        return FOOT.sub(lambda m: "[%s; %s]" % (m.group(1), args.hint), content)
    r = RP.ask(RP.messages(args.run, task, ev, upto, system=RP.fill(system, task) if system else None, edit_result=edit),
               port=args.port)
    if r.get("err"):
        return "error"
    if r["calls"]:
        name, a = r["calls"][0]
        return "call: " + ((str(a.get("command", "")).split() or ["?"])[0] if name == "run_command" else name)
    txt = r["text"].strip()
    NOTES.append(txt)
    return "RESTART" if txt.upper().startswith("RESTART") else "text: " + txt[:40]


NOTES = []
res = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for c in ex.map(run, points):
        res[c] += 1
n = sum(res.values())
print("%s | %d stuck decisions from %d tasks | system %s | hint: %s" % (args.run, n, len({x[0] for x in points}), args.system or "run's own", args.whole or args.hint))
for t in NOTES[:8]:
    print("      note:", t[:220].replace("\n", " "))
print("   RESTART %d (%.0f%%) | %s" % (res["RESTART"], 100 * res["RESTART"] / max(n, 1), res.most_common(8)))
