#!/usr/bin/env python3
"""Offline: when a run's patch touches some gold-changed functions but misses others (v18 r2: 22 of 112 tasks, and
tasks whose gold changes 2+ functions are solved 0-1 of 48 per run), would a deterministic "other places" list,
computed from the agent's own patch on the base code, have pointed at the missed gold functions?
Finders (all from the agent's diff and the base repository, nothing from gold):
  same   other places that contain a line the patch removed or changed (same stripped text, >= 15 chars)
  twin   other definitions with the same function name (other classes / modules)
  call   functions that call a changed function by name
usage: other_places.py <run>
"""
import ast, collections, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import patch_targets as PT  # noqa: E402

run = sys.argv[1]
valid = set((P / "task_lists/gradeable_correct_deps.txt").read_text().split())
tasks = {json.loads(l)["instance_id"]: json.loads(l) for l in open(P / "competition_data/tasks.jsonl")}
SKIP = re.compile(r"(^|/)(tests?|docs|docs_src|examples|scripts|benchmarks|tools)/")


def sources(task):
    tf, names = PT._members(task)
    out = {}
    for n, m in names.items():
        if n.endswith(".py") and m.isfile() and not SKIP.search(n) and not PT.is_test(n) and n.count("/") <= 5:
            if n in out or any(n.endswith("/" + k) or k.endswith("/" + n) for k in out):
                continue
            try:
                out[n] = tf.extractfile(m).read().decode("utf8", "replace")
            except Exception:
                pass
    return out


def defs(src):
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out = []

    def walk(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.append((ch.lineno, ch.end_lineno, prefix + ch.name, isinstance(ch, ast.ClassDef)))
                walk(ch, prefix + ch.name + ".")
    walk(tree, "")
    return out


def enclosing(ds, ln):
    best = None
    for s, e, n, is_cls in ds:
        if s <= ln <= e and (best is None or s >= best[0]):
            best = (s, n)
    return best[1] if best else "<module>"


def removed_lines(patch):
    out, f = [], None
    for line in patch.splitlines():
        if line.startswith("--- a/"):
            f = line[6:]
        elif line.startswith("-") and not line.startswith("---") and f and f.endswith(".py") and not PT.is_test(f):
            t = line[1:].strip()
            if len(t) >= 15 and not t.startswith(("#", '"""', "'''", "import ", "from ")):
                out.append(t)
    return out


tot = collections.Counter(); rows = []
for t in sorted(valid):
    pf = P / "results" / run / "patches" / f"{t}.patch"
    if not pf.exists() or not pf.read_text().strip():
        continue
    patch = pf.read_text()
    gold = {(f, n) for f, ns in PT.changed_targets(t, tasks[t]["patch"]).items() for n in ns if f.endswith(".py")}
    mine = {(f, n) for f, ns in PT.changed_targets(t, patch).items() for n in ns if f.endswith(".py")}
    hit, missed = gold & mine, gold - mine
    if not hit or not missed:
        continue
    src = sources(t)
    alld = {f: defs(s) for f, s in src.items()}
    found = collections.defaultdict(set)                         # finder -> {(file, func)}
    rem = set(removed_lines(patch))
    for f, s in src.items():
        for i, line in enumerate(s.split("\n"), 1):
            if line.strip() in rem:
                found["same"].add((f, enclosing(alld[f], i)))
    names = {n.split(".")[-1] for f, n in mine if n not in ("<module>", "<new file>")}
    names = {n for n in names if not (n.startswith("__") and n not in ("__call__", "__init__"))}
    for f, ds in alld.items():
        for s_, e_, n, is_cls in ds:
            if not is_cls and n.split(".")[-1] in names:
                found["twin"].add((f, n))
    calls = {n for n in names if n not in ("__init__", "__call__") and len(n) >= 4}
    if calls:
        pat = re.compile(r"\b(%s)\(" % "|".join(map(re.escape, sorted(calls))))
        for f, s in src.items():
            for i, line in enumerate(s.split("\n"), 1):
                if pat.search(line) and not line.lstrip().startswith(("def ", "async def ")):
                    found["call"].add((f, enclosing(alld[f], i)))
    for k in found:
        found[k] -= mine
    allf = set().union(*found.values()) if found else set()
    row = dict(task=t, hit=len(hit), missed=len(missed), listed=len(allf), got=len(allf & missed),
               by={k: (len(v), len(v & missed)) for k, v in found.items()})
    rows.append(row)
    tot["tasks"] += 1; tot["any missed gold listed"] += bool(allf & missed); tot["all missed gold listed"] += (missed <= allf)
    for k, v in found.items():
        tot[k + ": lists a missed gold function"] += bool(v & missed)
for r in rows:
    print("%-14s touched %d, missed %2d gold functions | listed %3d places, %2d of them missed gold | %s"
          % (r["task"], r["hit"], r["missed"], r["listed"], r["got"], r["by"]))
print(dict(tot))
import statistics
print("median places listed:", statistics.median([r["listed"] for r in rows]) if rows else 0)
