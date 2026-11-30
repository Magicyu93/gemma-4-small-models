#!/usr/bin/env python3
"""Replay two kinds of decisions from a run's traces under given sampling settings (scripts/eval/replay.py):
  A. the response right after a FAILED edit_file ("old_string not found"): same edit again / another edit / view ...
     and, for an edit, whether its old_string is in the file as it was at that point;
  B. the response that was the coder's FIRST edit_file in a task: is the regenerated edit's old_string in the file.
usage: replay_edits.py <run> <out.json> [--temp 0.2] [--top-k N] [--n 120] [--port 8001] [--tag name]
"""
import argparse, collections, glob, json, random, re, sys
import concurrent.futures as cf
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, patch_targets as PT, replay as RP  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("run"); ap.add_argument("out")
ap.add_argument("--temp", type=float, default=0.2); ap.add_argument("--top-p", type=float, default=0.95)
ap.add_argument("--top-k", type=int, default=0); ap.add_argument("--n", type=int, default=120)
ap.add_argument("--port", type=int, default=8001); ap.add_argument("--thinking", type=int, default=2048)
ap.add_argument("--system", default=""); ap.add_argument("--seed", type=int, default=7)
args = ap.parse_args()
system = Path(args.system).read_text() if args.system else None
extra = {"top_k": args.top_k} if args.top_k else None


def norm_path(p):
    return re.sub(r"^(/workspace/|\./)+", "", str(p or "").strip())


def in_file(text, old):
    """exact, or the same lines with other indentation (the harness's flexible match)"""
    if text is None or not old.strip():
        return None
    if old in text:
        return True
    lines = [l.strip() for l in old.strip("\n").split("\n")]
    fl = [l.strip() for l in text.split("\n")]
    return any(fl[i:i + len(lines)] == lines for i in range(len(fl) - len(lines) + 1))


points = []          # (kind, task, events, upto event, file states {path: text|None}, real next)
for p in sorted(glob.glob(str(P / "results" / args.run / "traces/trace_*.json"))):
    task = Path(p).name[6:-5]
    ev = A.load(p)
    coder = [e for e in ev if e.kind == "call" and e.author == "coder" and e.peer is not None]
    files, first_done = {}, False
    for i, e in enumerate(coder):
        if e.tool != "edit_file":
            continue
        fp = norm_path(e.args.get("filepath"))
        if fp not in files:
            files[fp] = PT.base_file(task, fp)
        if not first_done and i > 0:
            points.append(("B", task, ev, coder[i - 1], dict(files), e))
        first_done = True
        r = e.peer.result_json()
        old, new = str(e.args.get("old_string", "")), str(e.args.get("new_string", ""))
        if r.get("status") == "ok":
            files[fp] = files[fp].replace(old, new, 1) if files[fp] is not None and old in files[fp] else None
        elif "not found" in str(r.get("error_message", "")):
            points.append(("A", task, ev, e, dict(files), coder[i + 1] if i + 1 < len(coder) else None))
random.seed(args.seed)
a = [x for x in points if x[0] == "A"]; b = [x for x in points if x[0] == "B"]
random.shuffle(a); random.shuffle(b)
chosen = a[:args.n] + b[:args.n]


def classify(kind, task, upto, files, resp):
    if resp.get("err"):
        return "error"
    if not resp["calls"]:
        return "text only"
    name, ar = resp["calls"][0]
    if name == "edit_file":
        fp = norm_path(ar.get("filepath")); old = str(ar.get("old_string", ""))
        if fp not in files:
            files[fp] = PT.base_file(task, fp)
        ok = in_file(files[fp], old)
        same = kind == "A" and fp == norm_path(upto.args.get("filepath")) and old == str(upto.args.get("old_string", ""))
        if same:
            return "edit: same old_string again"
        return "edit: matches the file" if ok else "edit: file state unknown" if ok is None else "edit: does not match"
    if name == "run_command":
        w = (str(ar.get("command", "")).split() or ["?"])[0]
        return "view" if w in ("view", "cat", "sed", "head") else "search/grep" if w in ("search", "grep") else "other command"
    return name


def run(x):
    kind, task, ev, upto, files, real = x
    msgs = RP.messages(args.run, task, ev, upto, system=system)
    resp = RP.ask(msgs, port=args.port, temperature=args.temp, top_p=args.top_p, thinking=args.thinking, extra=extra)
    return kind, task, classify(kind, task, upto, files, resp), (resp.get("usage") or {}).get("prompt_tokens")


res = collections.defaultdict(collections.Counter); rows = []
with cf.ThreadPoolExecutor(4) as ex:
    for kind, task, c, ptok in ex.map(run, chosen):
        res[kind][c] += 1; rows.append((kind, task, c, ptok))
json.dump(rows, open(args.out, "w"))
print("run %s  temp %s top_k %s thinking %s  system %s" % (args.run, args.temp, args.top_k or "-", args.thinking, args.system or "run's own"))
for kind, title in (("A", "A. right after a failed edit_file"), ("B", "B. the coder's first edit_file, regenerated")):
    n = sum(res[kind].values())
    print("%s (%d decisions of %d in the run):" % (title, n, len(a) if kind == "A" else len(b)))
    for c, v in res[kind].most_common():
        print("   %3d  %3.0f%%  %s" % (v, 100 * v / max(n, 1), c))
