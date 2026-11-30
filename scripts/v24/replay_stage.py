#!/usr/bin/env python3
"""First response of an attempt's follow-on agent (v24d): its whole history is the previous agent's last text, as
context. What does it do after "DONE", after a command typed as text, after a plan sentence?
usage: replay_stage.py <submission dir> [--port 8003] [--n 12]"""
import collections, json, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import replay as RP  # noqa: E402

sub = Path(sys.argv[1])
port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8003
n = int(sys.argv[sys.argv.index("--n") + 1]) if "--n" in sys.argv else 12
system = (sub / "sub_agents/attempt_1.md").read_text()
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "edit_file", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]
tasks = [json.loads(l)["instance_id"] for l in open(P / "competition_data/tasks.jsonl")][5::10][:n]
CASES = {"DONE": "DONE", "typed command": "cd w1 && view rich/console.py 623 630",
         "plan": "I will fix the issue by ensuring that the value is checked before it is used in the loop.",
         "malformed": "<|tool_call>call:edit_file{filepath:w1/rich/default_styles.py,new_string:    x = 1}"}
for name, said in CASES.items():
    res = collections.Counter()
    for t in tasks:
        msgs = [{"role": "system", "content": 'You are an agent. Your internal name is "attempt_1b".\n\n' + RP.fill(system, t)},
                {"role": "user", "content": "For context:\n[attempt_1] said: " + said}]
        r = RP.ask(msgs, port=port, extra={"tools": tools})
        if r.get("err"):
            res["error"] += 1
        elif not r["calls"]:
            res["text: " + r["text"][:24]] += 1
        else:
            nm, a = r["calls"][0]
            res["setup" if nm == "run_skill_script" and "setup" in str(a.get("file_path", "")) else
                "run_command " + str(a.get("command", ""))[:24] if nm == "run_command" else nm] += 1
    print("%-14s %s" % (name, res.most_common(5)), flush=True)
