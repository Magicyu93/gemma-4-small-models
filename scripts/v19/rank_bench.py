#!/usr/bin/env python3
"""Offline (no model): how well does a file ranker find the gold file from the PROBLEM STATEMENT alone, on the base
snapshots? Compared with the model's own first `search` in real runs (v18 r2 / A4: gold file #1 in 36-41 of 109
tasks, in the top 5 in 50-73; resolved 7-10 when #1, 0-5 when #2-5, 1-2 when not listed).
usage: rank_bench.py
"""
import collections, json, math, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import patch_targets as PT  # noqa: E402

STOP = set("the a an and or of to in is it be for on with as by this that not are was from at if when use using "
           "should can we i you but have has do does get set new add fix bug issue error self none true false "
           "return import def class python file code value values which will would there their into also than "
           "then just like only more some any all one two may make makes".split())
SKIP = re.compile(r"(^|/)(tests?|testing|docs|docs_src|examples|scripts|benchmarks|tools|\.github)/")
valid = sorted(set((P / "task_lists/gradeable_correct_deps.txt").read_text().split()))
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P / "competition_data/tasks.jsonl")}


def split_ident(w):
    out = [w.lower()]
    for part in re.split(r"_+", w):
        out += [x.lower() for x in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", part)]
    return out


def toks(text):
    return [x for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text) for x in split_ident(w) if len(x) > 2 and x not in STOP]


def sources(task):
    tf, names = PT._members(task)
    out = {}
    for n, m in names.items():
        if n.endswith(".py") and m.isfile() and not SKIP.search(n) and not PT.is_test(n) and m.size < 400000:
            if any(n != k and (n.endswith("/" + k) or k.endswith("/" + n)) for k in out):
                continue
            out[n] = tf.extractfile(m).read().decode("utf8", "replace")
    # drop a top-level folder prefix duplicate
    short = {}
    for n, c in out.items():
        key = n
        short[key] = c
    return short


def rank(fs, statement, mode):
    names = []
    code_names = re.findall(r"`([^`\n]{2,60})`", statement)
    for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", statement):
        if len(w) > 2 and w.lower() not in STOP and w not in names:
            names.append(w)
    ident = [w for w in names if re.search(r"_|[a-z][A-Z]", w) or any(w in c for c in code_names)]
    q = collections.Counter(t for n in names for t in split_ident(n) if len(t) > 2 and t not in STOP)
    if mode == "idents" and ident:
        q = collections.Counter(t for n in ident for t in split_ident(n) if len(t) > 2 and t not in STOP)
    docs = {p: collections.Counter(toks(c) + toks(p.replace("/", " ").replace(".py", "")) * 3) for p, c in fs.items()}
    n_docs = len(docs) or 1
    avg = sum(sum(d.values()) for d in docs.values()) / n_docs or 1
    df = collections.Counter(t for d in docs.values() for t in d)
    use = ident if mode in ("idents", "bm25+defs") else []
    score = {}
    for p, d in docs.items():
        length = sum(d.values()); s = 0.0
        for t, qf in q.items():
            if t in d:
                idf = math.log(1 + (n_docs - df[t] + .5) / (df[t] + .5)); tf = d[t]
                s += idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * length / avg)) * min(qf, 3)
        c = fs[p]
        for n in use[:40]:
            if re.search(r"^\s*(?:async\s+)?(?:def|class)\s+%s\b" % re.escape(n), c, re.M):
                s += 8
            elif re.search(r"\b%s\b" % re.escape(n), c):
                s += 1.5
        score[p] = s
    return [p for p in sorted(score, key=lambda p: -score[p]) if score[p] > 0]


res = {m: collections.Counter() for m in ("bm25", "bm25+defs", "idents")}
n = 0
per = {}
for t in valid:
    gold = {f for f in re.findall(r"^\+\+\+ b/(\S+)", tasks[t]["patch"], re.M) if f.endswith(".py") and not SKIP.search(f) and not PT.is_test(f)}
    if not gold:
        continue
    fs = sources(t)
    if not fs:
        continue
    n += 1
    for m in res:
        r = rank(fs, tasks[t]["problem_statement"], m)
        k = next((i + 1 for i, p in enumerate(r) if p in gold or any(p.endswith("/" + g) or g.endswith("/" + p) for g in gold)), None)
        res[m]["#1" if k == 1 else "#2-3" if k and k <= 3 else "#4-5" if k and k <= 5 else "#6-10" if k and k <= 10 else "beyond 10 / none"] += 1
        per.setdefault(t, {})[m] = k
print("tasks with a gold .py source file:", n)
for m, c in res.items():
    print("  %-10s gold file #1: %d | top 3: %d | top 5: %d | top 10: %d" % (m, c["#1"], c["#1"] + c["#2-3"], c["#1"] + c["#2-3"] + c["#4-5"], n - c["beyond 10 / none"]))
json.dump(per, open(P / "results/replay/rank_bench.json", "w"))
