#!/usr/bin/env python3
"""Replay: the coder has landed an edit and then viewed the changed file again (in the real run its next edits used
the text from BEFORE its own change and failed: 27 of 33, 24 of 27, 22 of 22 ... in the edit loops that cost
solvable tasks). Does a closing note on that view ("these lines are your own change, already applied ...") make the
next edit match the file as it is now?
usage: replay_stale.py <run> [<run> ...] [--note "text with {a} {b}"] [--n 60] [--port 8003] [--system file]
"""
import argparse, collections, glob, json, random, re, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, patch_targets as PT, replay as RP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("runs", nargs="+"); ap.add_argument("--note", default=""); ap.add_argument("--n", type=int, default=60)
ap.add_argument("--port", type=int, default=8003); ap.add_argument("--per-task", type=int, default=3)
ap.add_argument("--system", default="")
args = ap.parse_args()
FOOT = re.compile(r"\[(\d+m\d+s of 8m used; [^\]\n]*)\]")


def norm_path(p):
    return re.sub(r"^(/workspace/|\./)+", "", str(p or "").strip())


def in_file(text, old):
    if text is None or not old.strip():
        return None
    if old in text:
        return True
    lines = [l.strip() for l in old.strip("\n").split("\n")]
    fl = [l.strip() for l in text.split("\n")]
    return any(fl[i:i + len(lines)] == lines for i in range(len(fl) - len(lines) + 1))


points = []
for run in args.runs:
    for p in sorted(glob.glob(str(P / "results" / run / "traces/trace_*.json"))):
        task = Path(p).name[6:-5]
        ev = A.load(p)
        agent = "coder" if any(e.author == "coder" for e in ev) else "swe_agent"
        coder = [e for e in ev if e.kind == "call" and e.author == agent and e.peer is not None]
        files, landed, mine = {}, {}, []            # landed: path -> (old, new) of the last landed edit
        for i, e in enumerate(coder):
            if e.tool == "edit_file":
                fp = norm_path(e.args.get("filepath"))
                if fp not in files:
                    files[fp] = PT.base_file(task, fp)
                old, new = str(e.args.get("old_string", "")), str(e.args.get("new_string", ""))
                if e.peer.result_json().get("status") == "ok":
                    files[fp] = files[fp].replace(old, new, 1) if files[fp] is not None and old in files[fp] else None
                    landed[fp] = (old, new)
            elif e.tool == "run_command" and e.command.strip().startswith("view") and FOOT.search(e.peer.content[-200:]):
                parts = e.command.split()
                fp = norm_path(parts[1]) if len(parts) > 1 else ""
                if fp in landed and files.get(fp) is not None and "You already viewed" not in e.peer.content:
                    new = landed[fp][1]
                    key = [l.strip() for l in new.split("\n") if len(l.strip()) >= 8]
                    if key and any(k in e.peer.content.replace("\\n", "\n").replace('\\"', '"') for k in key[:3]):
                        mine.append((run, task, ev, e, fp, files[fp], landed[fp], agent))
        random.seed(1); random.shuffle(mine)
        points += mine[:args.per_task]
random.seed(2); random.shuffle(points); points = points[:args.n]
SYSTEM = Path(args.system).read_text() if args.system else None


def run(x):
    r_, task, ev, upto, fp, text, (old, new), agent = x

    def edit(e, content):
        if e is not upto or not args.note:
            return content
        return FOOT.sub(lambda m: "[%s; %s]" % (m.group(1), args.note), content)
    system = RP.fill(SYSTEM, task) if SYSTEM else (
        (P / "results" / r_ / "submission_snapshot" / ("sub_agents/coder.md" if agent == "coder" else "system.md")).read_text())
    r = RP.ask(RP.messages(r_, task, ev, upto, agent=agent, system=system, edit_result=edit), port=args.port)
    if r.get("err"):
        return "error"
    if not r["calls"]:
        return "text only"
    name, a = r["calls"][0]
    if name == "edit_file":
        o = str(a.get("old_string", ""))
        if norm_path(a.get("filepath")) != fp:
            return "edit: another file"
        if in_file(text, o):
            return "edit: matches the file as it is now"
        return "edit: STALE (text from before its own change)" if in_file(text.replace(new, old, 1), o) else "edit: does not match"
    if name == "run_command":
        w = (str(a.get("command", "")).split() or ["?"])[0]
        return {"view": "view", "tests": "tests", "pytest": "tests", "review": "review", "repro": "repro"}.get(w, "other command")
    return name


res = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for c in ex.map(run, points):
        res[c] += 1
n = sum(res.values())
print("%s | %d views of its own landed change, %d tasks | note: %s" % (",".join(args.runs), n, len({x[1] for x in points}), args.note or "(none)"))
for c, v in res.most_common():
    print("   %3d  %3.0f%%  %s" % (v, 100 * v / max(n, 1), c))
