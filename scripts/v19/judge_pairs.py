#!/usr/bin/env python3
"""Can E4B pick the right patch out of two? For each valid task that has both a resolved and an unresolved patch in the
recent runs, sample pairs (one of each, random order) and ask the model which one fixes the issue. No sandbox.

usage: judge_pairs.py [--pairs 6] [--out results/replay/judge_pairs.json] [--prompt plain|reason] [--thinking 2048]
"""
import collections
import concurrent.futures as cf
import json
import random
import re
import sys
import urllib.request
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import replay as R  # noqa: E402


def arg(name, default):
    return type(default)(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


PAIRS, OUT, PROMPT, THINK = arg("--pairs", 6), arg("--out", "results/replay/judge_pairs.json"), arg("--prompt", "plain"), arg("--thinking", 2048)
RECENT = re.compile(r"^(v16|v18|v19|v2\d)")
valid = set((P / "task_lists/gradeable_correct_deps.txt").read_text().split())
statements = {json.loads(l)["instance_id"]: json.loads(l)["problem_statement"] for l in open(P / "competition_data/tasks.jsonl")}

dirs = [d for d in sorted((P / "results").iterdir()) if RECENT.match(d.name) and (d / "task_results.jsonl").exists()]
dirs += [d for d in sorted((P / "results/bench24").iterdir()) if d.is_dir() and (d / "task_results.jsonl").exists()]
ok, bad = collections.defaultdict(list), collections.defaultdict(list)
for d in dirs:
    for l in (d / "task_results.jsonl").read_text().splitlines():
        if not l.strip():
            continue
        j = json.loads(l)
        t = j["instance_id"]
        f = d / "patches" / f"{t}.patch"
        if t not in valid or not f.exists():
            continue
        txt = f.read_text()
        if not txt.strip() or len(txt) > 6000:
            continue
        side = ok if j.get("resolved") else bad
        if txt not in side[t]:
            side[t].append(txt)


def files(patch):
    return frozenset(re.findall(r"^diff --git a/(\S+)", patch, re.M))


SYSTEM = "You are a careful senior engineer reviewing two candidate patches for the same GitHub issue. Exactly one of them is correct."
ASK = {
    "plain": "Which patch fixes the issue correctly? Answer with the single letter A or B.",
    "reason": "Compare what each patch changes with what the issue asks for. Give one sentence per patch, then a last line "
              "that is exactly `ANSWER: A` or `ANSWER: B`.",
}[PROMPT]


def one(job):
    t, good, wrong, good_first, port = job
    a, b = (good, wrong) if good_first else (wrong, good)
    user = "## The issue\n%s\n\n## Patch A\n```diff\n%s\n```\n\n## Patch B\n```diff\n%s\n```\n\n%s" % (statements[t], a, b, ASK)
    body = {"model": R.MODEL, "temperature": 0.2, "top_p": 0.95, "max_tokens": 3072,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            "chat_template_kwargs": {"enable_thinking": THINK > 0}}
    if THINK:
        body["thinking_token_budget"] = THINK
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % port, json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    try:
        text = (json.load(urllib.request.urlopen(req, timeout=600))["choices"][0]["message"].get("content") or "").strip()
    except Exception as exc:
        text = "ERR " + str(exc)[:100]
    m = re.findall(r"\b([AB])\b", text.split("ANSWER:")[-1] if "ANSWER:" in text else text[-40:] if PROMPT == "reason" else text[:40])
    pick = m[-1] if m else None
    right = None if pick is None else (pick == "A") == good_first
    return dict(task=t, good_first=good_first, pick=pick, right=right, same_files=files(good) == files(wrong), text=text[-300:])


random.seed(7)
jobs = []
for t in sorted(ok):
    if t not in bad:
        continue
    for i in range(PAIRS):
        jobs.append((t, random.choice(ok[t]), random.choice(bad[t]), random.random() < 0.5, (8001, 8003)[len(jobs) % 2]))
print("%d runs, %d tasks with both kinds, %d pairs" % (len(dirs), len({j[0] for j in jobs}), len(jobs)), flush=True)
with cf.ThreadPoolExecutor(8) as ex:
    res = list(ex.map(one, jobs))
(P / OUT).write_text(json.dumps(res, indent=1))

got = [r for r in res if r["right"] is not None]
print("answered %d of %d | right %d = %.0f%%" % (len(got), len(res), sum(r["right"] for r in got), 100 * sum(r["right"] for r in got) / max(1, len(got))))
print("picked A %d%% | right when the good patch is A: %.0f%%, when B: %.0f%%" % (
    100 * sum(r["pick"] == "A" for r in got) / max(1, len(got)),
    100 * sum(r["right"] for r in got if r["good_first"]) / max(1, sum(r["good_first"] for r in got)),
    100 * sum(r["right"] for r in got if not r["good_first"]) / max(1, sum(not r["good_first"] for r in got))))
for label, sel in (("same files", True), ("different files", False)):
    g = [r for r in got if r["same_files"] == sel]
    print("  %-16s %3d pairs, right %.0f%%" % (label, len(g), 100 * sum(r["right"] for r in g) / max(1, len(g))))
per = collections.defaultdict(list)
for r in got:
    per[r["task"]].append(r["right"])
print("per task (right of asked): " + "  ".join("%s %d/%d" % (t, sum(v), len(v)) for t, v in sorted(per.items())))
print("mean of per-task accuracy: %.0f%%" % (100 * sum(sum(v) / len(v) for v in per.values()) / max(1, len(per))))
