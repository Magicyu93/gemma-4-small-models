#!/usr/bin/env python3
"""Decisions deep in an edit_file loop (third or later failed edit in a row): what does the agent do next, as it was
and when the last edit instead answered that the file is gone (what edit_file says once the attempt's copy is emptied)?
usage: replay_editloop.py <run dir> [--port 8001] [--max 20] [--samples 3] [--variant asis|notfound|empty]"""
import collections, concurrent.futures as cf, glob, json, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

d = sys.argv[1]
opt = lambda n, dflt: type(dflt)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else dflt
port, MAX, N, variant = opt("--port", 8001), opt("--max", 20), opt("--samples", 3), opt("--variant", "asis")
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "edit_file", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]


def failed(e):
    return e.kind == "call" and e.tool == "edit_file" and e.peer is not None and e.peer.result_json().get("status") != "ok"


cases = []
for p in sorted(glob.glob(d + "/groups/*/traces/trace_*.json") + glob.glob(d + "/traces/trace_*.json")):
    t = p.split("trace_")[1][:-5]
    ev = A.load(p)
    for a in ("attempt_1", "attempt_2"):
        mine = [e for e in ev if e.author == a and e.kind in ("call", "final", "text")]
        run = 0
        for i, e in enumerate(mine):
            run = run + 1 if failed(e) else 0
            if run == 4:                                    # one decision per attempt: after the fourth failed edit in a row
                cases.append((t, a, mine[:i + 1]))
                break
step = max(1, len(cases) // MAX)
cases = cases[::step][:MAX]
print("%d decisions after four failed edits in a row, variant %s, %d samples each" % (len(cases), variant, N), flush=True)


def one(job):
    t, a, mine = job
    last = mine[-1]
    k = a[len("attempt_")]
    system = (Path(d) / "submission_snapshot/sub_agents" / ("attempt_%s.md" % k)).read_text()
    system = 'You are an agent. Your internal name is "%s".\n\n' % a + RP.fill(system, t)
    path = str(last.args.get("filepath", ""))
    new = {"notfound": "File '%s' not found in workspace." % path,
           "empty": "File '%s' is empty. Use write_file to populate an empty or newly created file." % path}.get(variant)
    fix = (lambda e, c: json.dumps({"status": "error", "error_type": "FileEditError", "error_message": new}) if e is last else c) if new else None
    msgs = RP.messages(None, t, mine, last, agent=a, system=system, edit_result=fix)
    out = []
    for _ in range(N):
        r = RP.ask(msgs, port=port, extra={"tools": tools})
        if r.get("err"):
            out.append("error")
        elif r["calls"]:
            name, args = r["calls"][0]
            cmd = str((args or {}).get("command", "")).split("&&")[-1].strip().split(" ")[0] if name == "run_command" else ""
            out.append(name + (":" + cmd if cmd else ""))
        else:
            out.append("DONE" if r["text"].strip().strip(".").upper() == "DONE" else "text")
    return out


tot = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for res in ex.map(one, cases):
        tot.update(res)
print(variant, dict(tot.most_common()))
