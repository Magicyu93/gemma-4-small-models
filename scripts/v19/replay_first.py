#!/usr/bin/env python3
"""First response of a single-agent submission whose prompt carries the issue ({problem_description}), for all tasks:
  pass1    history = the task message                       (does it call setup first?)
  nudge    history = only the harness's continue message    (fresh restart: does it call setup first?)
usage: replay_first.py <system.md> pass1|nudge [--port 8003]
"""
import collections, glob, json, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

system, mode = Path(sys.argv[1]).read_text(), sys.argv[2]
port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8003
NOTE = sys.argv[sys.argv.index("--note") + 1] if "--note" in sys.argv else ""
NUDGE = ("Please continue your work using the available tools, or call submit_patch when you have completed and "
         "verified your changes.")
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P / "competition_data/tasks.jsonl")}


def run(t):
    ev = A.load(P / "results/v18_e4b_fixed129_r2/traces" / f"trace_{t}.json")
    task_msg = next(e.content for e in ev if e.kind == "task")
    msgs = [{"role": "system", "content": RP.fill(system, t, NOTE)},
            {"role": "user", "content": task_msg if mode == "pass1" else NUDGE}]
    r = RP.ask(msgs, port=port)
    if r.get("err"):
        return "error"
    if not r["calls"]:
        return "text: " + r["text"][:30]
    name, a = r["calls"][0]
    if name == "run_skill_script":
        return "setup" if "setup" in str(a.get("file_path", "")) and a.get("skill_name") == "scripts" else "skill call, wrong args: %s" % json.dumps(a)[:50]
    return "other: " + ((str(a.get("command", "")).split() or ["?"])[0] if name == "run_command" else name)


res = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for c in ex.map(run, sorted(tasks)):
        res[c] += 1
print(mode, "| setup first: %d of %d |" % (res["setup"], sum(res.values())), res.most_common(8))
