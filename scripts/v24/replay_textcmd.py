#!/usr/bin/env python3
"""Decisions where an attempt replied with text that is not DONE (a command typed as text, a plan, a malformed call):
regenerate that response from the same history, as it was and with reworded instructions.
usage: replay_textcmd.py <run dir> [<run dir> ...] [--port 8001] [--k 4] [--variant asis|reworded]"""
import collections, glob, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

args = [a for a in sys.argv[1:] if not a.startswith("--")]
opt = lambda n, d: type(d)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else d
port, K, variant = opt("--port", 8001), opt("--k", 4), opt("--variant", "asis")
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "edit_file", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]


def reword_system(s, k):
    w = "w" + k
    s = s.replace("Start every shell command with `cd %s && `, and in edit_file write file paths as %s/FILE." % (w, w),
                  "In every run_command call the command begins with cd %s && , and in every edit_file call the filepath begins with %s/." % (w, w))
    assert "In every run_command call" in s
    return s


def reword_result(content, k):
    w = "w" + k
    content = content.replace("Start every command with `cd %s && `, for example cd %s && view %s/FILE 10 60. In edit_file, file paths start with %s/." % (w, w, w, w),
                              "In every run_command call the command begins with cd %s && , for example run_command with command cd %s && view %s/FILE 10 60. In every edit_file call the filepath begins with %s/." % (w, w, w, w))
    return re.sub(r"next: run_command with command (cd %s && [^;\]\\]*)" % w, r"next: call the run_command tool with command \1", content)


cases = []
for d in args:
    for p in sorted(glob.glob(d + "/groups/*/traces/trace_*.json") + glob.glob(d + "/traces/trace_*.json")):
        t = p.split("trace_")[1][:-5]
        ev = A.load(p)
        for i, e in enumerate(ev):
            if e.kind in ("final", "text") and e.author.startswith("attempt_") and (e.content or "").strip().strip(".").upper() != "DONE":
                mine = [x for x in ev[:i] if x.kind == "task" or x.author == e.author]
                if len(mine) > 2 and mine[-1].kind in ("result", "call"):
                    cases.append((d, t, e.author, mine, (e.content or "")[:40]))
print("%d decisions, %d samples each, variant %s" % (len(cases), K, variant), flush=True)
tot = collections.Counter()
for d, t, author, mine, said in cases:
    k = author[len("attempt_")]
    system = (Path(d) / "submission_snapshot/sub_agents" / ("attempt_%s.md" % k)).read_text()
    if variant == "reworded":
        system = reword_system(system, k)
    system = 'You are an agent. Your internal name is "%s".\n\n' % author + RP.fill(system, t)
    fix = (lambda e, c: reword_result(c, k)) if variant == "reworded" else None
    msgs = RP.messages(None, t, mine, mine[-1], agent=author, system=system, edit_result=fix)
    row = collections.Counter()
    for _ in range(K):
        r = RP.ask(msgs, port=port, extra={"tools": tools})
        kind = "error" if r.get("err") else "tool call" if r["calls"] else "DONE" if r["text"].strip().strip(".").upper() == "DONE" else "text"
        row[kind] += 1
    tot.update(row)
    print("  %-14s %-10s real: %-42r -> %s" % (t, author, said, dict(row)), flush=True)
print(variant, dict(tot))
