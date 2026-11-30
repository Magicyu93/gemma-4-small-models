#!/usr/bin/env python3
"""Decisions right after a refused command (time over / calls used up): does the agent reply DONE or call again?
Regenerated from the same history, as it was and with the refusals reworded as completion.
usage: replay_refusal.py <run dir> [--port 8001] [--max 24] [--variant asis|complete]"""
import collections, glob, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

d = sys.argv[1]
opt = lambda n, dflt: type(dflt)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else dflt
port, MAX, variant = opt("--port", 8001), opt("--max", 24), opt("--variant", "asis")
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "edit_file", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]
REF = re.compile(r"(The time for this attempt is over and the commands are switched off|This attempt has used its calls and the commands are switched off)\. Do not call any tool\. Reply with the single word DONE: your changes are collected as they are\.")
NEW = "Your work on this task is complete and has been handed in. Nothing more can be changed. Reply with the single word DONE."
ALMOST = re.compile(r"time is almost up: reply with the single word DONE now")


NEW2 = "Patch collected. This attempt is closed: no command or edit has any effect now. Your final answer is the single word DONE."
RULE = ("\n\nWhen a result says that your attempt is closed or complete, reply with the single word DONE and make no tool call: "
        "nothing you call after that has any effect.")


def reword(c):
    c = REF.sub(NEW2 if variant == "closed" else NEW, c)
    return ALMOST.sub("your work is complete and handed in: reply with the single word DONE now", c)


cases = []
for p in sorted(glob.glob(d + "/groups/*/traces/trace_*.json") + glob.glob(d + "/traces/trace_*.json")):
    t = p.split("trace_")[1][:-5]
    ev = A.load(p)
    per = collections.Counter()
    for i, e in enumerate(ev):
        if e.kind == "call" and e.author.startswith("attempt_") and e.peer is not None and REF.search(e.peer.content or ""):
            if per[e.author] >= 3:
                continue
            per[e.author] += 1
            # this agent's own history: from the last event by someone else in its branch (previous stage's text) on
            base = e.author[:len("attempt_1")]
            start = 0
            for j in range(i, -1, -1):
                x = ev[j]
                if x.kind in ("final", "text") and x.author.startswith(base) and x.author != e.author:
                    start = j
                    break
            mine = [x for x in ev[start:i + 1] if x.author == e.author or (x.kind in ("final", "text") and x.author.startswith(base))]
            nxt = next((x for x in ev[i + 1:] if x.author == e.author and x.kind in ("call", "final", "text")), None)
            real = "none" if nxt is None else "call" if nxt.kind == "call" else "DONE" if (nxt.content or "").strip().strip(".").upper() == "DONE" else "text"
            cases.append((t, e.author, mine, real))
cases = cases[:MAX]
print("%d decisions after a refusal, variant %s | in the real run: %s" % (len(cases), variant, dict(collections.Counter(c[3] for c in cases))), flush=True)
tot = collections.Counter()
for t, author, mine, real in cases:
    k = author[len("attempt_")]
    system = (Path(d) / "submission_snapshot/sub_agents" / ("attempt_%s.md" % k)).read_text()
    system = 'You are an agent. Your internal name is "%s".\n\n' % author + RP.fill(system, t)
    if variant == "closed":
        system = system.replace("\n\nEvery command ends with a line in square brackets", RULE + "\n\nEvery command ends with a line in square brackets")
        assert RULE in system
    fix = (lambda e, c: reword(c)) if variant in ("complete", "closed") else None
    msgs = RP.messages(None, t, mine, mine[-1], agent=author, system=system, edit_result=fix)
    r = RP.ask(msgs, port=port, extra={"tools": tools})
    kind = "error" if r.get("err") else "call" if r["calls"] else "DONE" if r["text"].strip().strip(".").upper() == "DONE" else "text"
    tot[kind] += 1
print(variant, dict(tot))
