#!/usr/bin/env python3
"""Model-judged part of pipeline stage 1 (the task itself): a one-off rubric pass over the 129 problem statements.
The rule-based columns are in task_nature.py; this adds a reader's judgement, kept in task_lists/task_judge.csv with
a reason per task so every score can be checked. task_nature.py merges the columns (judge_*) when the file exists.

  judge.py pack    write results/.eval_cache/judge/batch_<n>.json (statement, gold patch, test patch per task) and
                   rubric.md next to them; a judge (a Claude subagent, 2026-11-23) reads one batch and writes
                   out_<n>.json = [{"task", "explains", "repro", "locates", "sufficient", "missing", "why"}, ...]
  judge.py merge   check the out_<n>.json files and write task_lists/task_judge.csv
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "results" / ".eval_cache" / "judge"
OUT = ROOT / "task_lists" / "task_judge.csv"
BATCHES = 6
CUT = {"problem_statement": 7000, "patch": 5000, "test_patch": 5000}
FIELDS = {"explains": (0, 3), "repro": (0, 2), "locates": (0, 2), "sufficient": (0, 3)}

RUBRIC = """# Rubric: how good is this task's problem statement?

Each task is a GitHub pull request turned into a bug-fixing task. An agent gets ONLY the problem statement and the
repository at the commit before the fix. It must change the source so that hidden tests pass. You are given, per
task: the statement, the reference ("gold") patch and the hidden test patch (long ones are cut, marked [cut]).

Rate every task. First three scores: judge the STATEMENT ALONE, as an engineer who has the repository but has not
seen the patch or the tests. PR-template text (checklists, "Type of changes", HTML comments) is not explanation.

explains (0-3): does it explain the issue or the change wanted?
  0  nothing: a bare title, a link or issue number, or template text only
  1  vague: the topic is clear, but not what is wrong or what exactly should change
  2  clear: says what is wrong or what to change well enough to start; some details are left open
  3  precise: the current behaviour, the wanted behaviour and the scope are all stated

repro (0-2): does it contain something to reproduce or check the behaviour with?
  0  no example
  1  a scenario, input, or error described in words, or a partial snippet
  2  a runnable example, or an exact input with its expected output

locates (0-2): does it say where in the code to work?
  0  names no code
  1  names an API, feature, option or symbol one can search for
  2  names the file, function or class that has to change

Last score: now use the gold patch and the tests.

sufficient (0-3): could a competent engineer, from the statement and the repository alone, write a fix that passes
these hidden tests?
  0  no: the tests need names, signatures, exact messages or behaviour that cannot be inferred
  1  unlikely: major design choices have to be guessed the same way as the gold patch
  2  likely: the natural fix passes; only minor ambiguity
  3  yes: the statement determines the tested behaviour

missing: at most 12 words: the most important thing the tests need that the statement does not give
         ("" when nothing is missing)
why: one sentence, at most 25 words, giving the reason for the sufficient score

Be strict and consistent: the same evidence gets the same score in every task. Do not reward length.

Output: a JSON array, one object per task, in the order given:
  {"task": "<id>", "explains": 0-3, "repro": 0-2, "locates": 0-2, "sufficient": 0-3, "missing": "...", "why": "..."}
"""


def tasks():
    return [json.loads(l) for l in open(ROOT / "competition_data" / "tasks.jsonl")]


def pack():
    DIR.mkdir(parents=True, exist_ok=True)
    (DIR / "rubric.md").write_text(RUBRIC)
    ts = sorted(tasks(), key=lambda t: t["instance_id"])
    for b in range(BATCHES):
        rows = []
        for t in ts[b::BATCHES]:      # interleaved, so every batch has the same mix of repos
            row = {"task": t["instance_id"], "repo": t["repo"]}
            for k, n in CUT.items():
                v = t[k].replace("\r\n", "\n")
                row[k] = v if len(v) <= n else v[:n] + "\n[cut]"
            rows.append(row)
        (DIR / f"batch_{b}.json").write_text(json.dumps(rows, indent=1))
        print(f"batch_{b}.json: {len(rows)} tasks, {(DIR / f'batch_{b}.json').stat().st_size // 1000} kB")


def merge():
    ids = {t["instance_id"] for t in tasks()}
    rows, bad = {}, []
    for f in sorted(DIR.glob("out_*.json")):
        for r in json.loads(f.read_text()):
            tid = r.get("task")
            if tid not in ids:
                bad.append(f"{f.name}: unknown task {tid}")
                continue
            for k, (lo, hi) in FIELDS.items():
                if not isinstance(r.get(k), int) or not lo <= r[k] <= hi:
                    bad.append(f"{f.name}: {tid} {k}={r.get(k)!r}")
            rows[tid] = r
    missing = sorted(ids - set(rows))
    if bad or missing:
        sys.exit("\n".join(bad + ([f"not judged: {' '.join(missing)}"] if missing else [])))
    cols = ["task", *FIELDS, "missing", "why"]
    tmp = OUT.with_name(f".{OUT.name}.tmp")
    with open(tmp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for tid in sorted(rows, key=lambda x: (x.rsplit("_", 1)[0], int(x.rsplit("_", 1)[1]))):
            w.writerow(rows[tid])
    tmp.replace(OUT)
    print(f"wrote {OUT.relative_to(ROOT)} ({len(rows)} tasks)")


if __name__ == "__main__":
    {"pack": pack, "merge": merge}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: sys.exit(__doc__))()
