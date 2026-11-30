#!/usr/bin/env python3
"""Replay the coder's response right after a helper result whose footer names the next step (e.g. after `tests`:
"[2m10s of 8m used; next: review, then submit_patch]"), with the footer as it was or reworded. In v18 r2, 11 of the 33
tasks with a malformed helper call (`call:review` sent as a tool, unparseable -> nudge -> restart loop) slipped right
after this footer.
usage: replay_footer.py <run> --match "next: review, then submit_patch" [--new "..."] [--n 80] [--port 8003]
"""
import argparse, collections, glob, json, random, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run"); ap.add_argument("--match", required=True); ap.add_argument("--new", default="")
ap.add_argument("--n", type=int, default=80); ap.add_argument("--port", type=int, default=8003)
ap.add_argument("--temp", type=float, default=0.2); ap.add_argument("--per-task", type=int, default=3)
ap.add_argument("--system", default="", help="system prompt file; {problem_description} is filled in per task")
args = ap.parse_args()
SYSTEM = Path(args.system).read_text() if args.system else None
STATEMENTS = {json.loads(l)["instance_id"]: json.loads(l)["problem_statement"] for l in open(P / "competition_data/tasks.jsonl")}
points = []
for p in sorted(glob.glob(str(P / "results" / args.run / "traces/trace_*.json"))):
    task = Path(p).name[6:-5]
    ev = A.load(p)
    mine = [(task, ev, e) for e in ev if e.kind == "call" and e.author == "coder" and e.peer is not None
            and args.match in (e.peer.content or "")[-300:]]
    random.seed(1); random.shuffle(mine)
    points += mine[:args.per_task]
random.seed(2); random.shuffle(points)
points = points[:args.n]


def run(x):
    task, ev, upto = x

    def edit(e, content):
        return content.replace(args.match, args.new) if (args.new and e is upto) else content
    system = RP.fill(SYSTEM, task) if SYSTEM else None
    r = RP.ask(RP.messages(args.run, task, ev, upto, system=system, edit_result=edit), port=args.port, temperature=args.temp)
    if r.get("err"):
        return "error"
    if r["calls"]:
        name, a = r["calls"][0]
        return "valid: " + ((str(a.get("command", "")).split() or ["?"])[0] if name == "run_command" else name)
    return "MALFORMED: " + r["text"][:34] if "<|tool_call>" in r["text"] or r["text"].startswith("call:") else "text only"


res = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for c in ex.map(run, points):
        res[c] += 1
n = sum(res.values()); bad = sum(v for k, v in res.items() if not k.startswith("valid"))
print("%s | %d decisions, %d tasks | system: %s | footer: %s" % (args.run, n, len({x[0] for x in points}), args.system or "run's own", args.new or "(as in the run) " + args.match))
print("   not a valid call: %d (%.0f%%) | %s" % (bad, 100 * bad / max(n, 1), res.most_common(9)))
