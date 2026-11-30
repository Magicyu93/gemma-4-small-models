#!/usr/bin/env python3
"""Replay: after a FAILED edit_file, compare the coder's next response in its real (long) history with its response in
a FRESH history that holds only the task, the setup result and one clean `view` of the region it was trying to edit.
Does a clean, short context make the edit land? (real history, v18 r2, 100 decisions: matching edit 4%, view 18%,
another failing edit 59%.)
usage: replay_fresh.py <run> [--n 80] [--port 8003]
"""
import argparse, collections, glob, json, random, re, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, patch_targets as PT, replay as RP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run"); ap.add_argument("--n", type=int, default=80); ap.add_argument("--port", type=int, default=8003)
ap.add_argument("--per-task", type=int, default=3); ap.add_argument("--note", default="")
args = ap.parse_args()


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


def region(text, old):
    """(first, last) 1-based lines of the file around the place the failed old_string was aiming at, or None"""
    fl = text.split("\n")
    want = [l.strip() for l in old.split("\n") if len(l.strip()) >= 8]
    if not want:
        return None
    pos = [i for i, l in enumerate(fl) if l.strip() in set(want)]
    if not pos:
        return None
    best, bi = 0, pos[0]
    for i in pos:                                   # densest 40-line window
        c = sum(1 for j in pos if i <= j < i + 40)
        if c > best:
            best, bi = c, i
    a = max(0, bi - 8); b = min(len(fl), bi + max(30, len(want) + 12))
    return a + 1, b


points = []
for p in sorted(glob.glob(str(P / "results" / args.run / "traces/trace_*.json"))):
    task = Path(p).name[6:-5]
    ev = A.load(p)
    coder = [e for e in ev if e.kind == "call" and e.author == "coder" and e.peer is not None]
    files, mine = {}, []
    for e in coder:
        if e.tool != "edit_file":
            continue
        fp = norm_path(e.args.get("filepath"))
        if fp not in files:
            files[fp] = PT.base_file(task, fp)
        r = e.peer.result_json()
        old, new = str(e.args.get("old_string", "")), str(e.args.get("new_string", ""))
        if r.get("status") == "ok":
            files[fp] = files[fp].replace(old, new, 1) if files[fp] is not None and old in files[fp] else None
        elif "not found" in str(r.get("error_message", "")) and files[fp] is not None:
            reg = region(files[fp], old)
            if reg:
                mine.append((task, ev, e, fp, files[fp], reg))
    random.seed(1); random.shuffle(mine)
    points += mine[:args.per_task]
random.seed(2); random.shuffle(points); points = points[:args.n]


def run(x):
    task, ev, failed, fp, text, (a, b) = x
    first_coder = next(i for i, e in enumerate(ev) if e.author == "coder")
    msgs = RP.messages(args.run, task, ev[:first_coder], ev[first_coder - 1])
    fl = text.split("\n")
    used = int(failed.t)
    out = "%s lines %d-%d of %d (exact file text below, no line numbers):\n%s\n[%dm%02ds of 8m used; find the code]\n" % (
        fp, a, b, len(fl), "\n".join(fl[a - 1:b]), used // 60, used % 60)
    if args.note:
        msgs.append({"role": "user", "content": args.note.format(fp=fp, a=a, b=b)})
    msgs.append({"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {
        "name": "run_command", "arguments": json.dumps({"command": "view %s %d %d" % (fp, a, b)})}}]})
    msgs.append({"role": "tool", "tool_call_id": "call_1",
                 "content": json.dumps({"status": "ok", "stdout": out, "stderr": "", "exit_code": 0})})
    r = RP.ask(msgs, port=args.port)
    if r.get("err"):
        return "error"
    if not r["calls"]:
        return "text only"
    name, ar = r["calls"][0]
    if name == "edit_file":
        f2 = norm_path(ar.get("filepath"))
        ok = in_file(text if f2 == fp else PT.base_file(task, f2), str(ar.get("old_string", "")))
        return "edit: matches the file" if ok else "edit: does not match"
    if name == "run_command":
        w = (str(ar.get("command", "")).split() or ["?"])[0]
        return "view" if w in ("view", "cat", "sed", "head") else "search/grep" if w in ("search", "grep") else "other command"
    return name


res = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for c in ex.map(run, points):
        res[c] += 1
n = sum(res.values())
print("%s | FRESH history (task + setup + one view of the target region) at %d failed-edit points, %d tasks" % (args.run, n, len({x[0] for x in points})))
for c, v in res.most_common():
    print("   %3d  %3.0f%%  %s" % (v, 100 * v / max(n, 1), c))
