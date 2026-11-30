"""Files and functions a unified diff changes, resolved against the task's base snapshot (scripts/eval/metrics.py).

changed_targets(task_id, patch_text) -> {path: sorted list of innermost enclosing 'def/class' qualified names
(or '<module>')} for non-test .py files; non-.py files map to []. Test files (and conftest) are skipped.
Base files are read out of competition_data/snapshots/<task>.tgz and cached in results/.eval_cache/base/.
"""
from __future__ import annotations

import ast
import atexit
import functools
import hashlib
import json
import re
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / "competition_data" / "snapshots"
CACHE = ROOT / "results" / ".eval_cache" / "targets.json"
DEFS_CACHE = ROOT / "results" / ".eval_cache" / "defs.json"   # {task:path: [[start, end, name, depth], ...] | "missing" | "unparsable"}
_cache: dict | None = None
_defs_cache: dict | None = None
TEST_RE = re.compile(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|conftest\.py$")


def is_test(p: str) -> bool:
    return bool(TEST_RE.search(p))


@functools.lru_cache(maxsize=8)
def _members(task_id: str):
    tf = tarfile.open(SNAP / f"{task_id}.tgz")
    names = {}
    for m in tf.getmembers():
        n = m.name
        while n.startswith("./"):
            n = n[2:]
        parts = n.split("/", 1)
        names[n] = m
        if len(parts) == 2:
            names.setdefault(parts[1], m)   # tolerate a top-level folder
    return tf, names


BASE_CACHE = ROOT / "results" / ".eval_cache" / "base"   # <task>.json: {path: text | None}, only files asked for
_base_cache: dict[str, dict] = {}


def base_file(task_id: str, path: str) -> str | None:
    """Text of a file in the task's base snapshot (None when it isn't there). Cached on disk per task: opening the
    snapshot tgz takes about a second."""
    c = _base_cache.get(task_id)
    if c is None:
        try:
            c = json.loads((BASE_CACHE / f"{task_id}.json").read_text())
        except (OSError, ValueError):
            c = {}
        _base_cache[task_id] = c
    if path not in c:
        c[path] = _read_base(task_id, path)
        BASE_CACHE.mkdir(parents=True, exist_ok=True)
        tmp = BASE_CACHE / f".{task_id}.{id(c)}.tmp"
        tmp.write_text(json.dumps(c))
        tmp.replace(BASE_CACHE / f"{task_id}.json")
    return c[path]


def _read_base(task_id: str, path: str) -> str | None:
    try:
        tf, names = _members(task_id)
    except (OSError, tarfile.TarError):
        return None
    m = names.get(path)
    if m is None or not m.isfile():
        return None
    return tf.extractfile(m).read().decode("utf8", "replace")


def parse_diff(patch: str) -> dict[str, list[int]]:
    """{old path (or new path for added files): old-side line numbers touched (removed lines, or the line
    before an insertion)}"""
    out: dict[str, list[int]] = {}
    cur, old_ln = None, 0
    for line in patch.splitlines():
        if line.startswith("--- "):
            p = line[4:].split("\t")[0]
            cur = None if p == "/dev/null" else re.sub(r"^a/", "", p)
            continue
        if line.startswith("+++ "):
            p = re.sub(r"^b/", "", line[4:].split("\t")[0])
            if cur is None:
                cur = p
            out.setdefault(cur, [])
            continue
        m = re.match(r"@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@", line)
        if m:
            old_ln = int(m.group(1))
            continue
        if cur is None or not line or line.startswith("\\"):
            continue
        if line[0] == "-":
            out[cur].append(old_ln)
            old_ln += 1
        elif line[0] == "+":
            out[cur].append(max(old_ln - 1, 1))
        elif line[0] == " ":
            old_ln += 1
    return out


def _defs(src: str):
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return None
    out = []

    def walk(node, depth, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                out.append((start, ch.end_lineno, prefix + ch.name, depth))
                walk(ch, depth + 1, prefix + ch.name + ".")
    walk(tree, 0, "")
    return out


def _save():
    for data, path in ((_cache, CACHE), (_defs_cache, DEFS_CACHE)):
        if data is not None:
            tmp = path.with_suffix(f".{id(data)}.tmp")
            tmp.write_text(json.dumps(data))
            tmp.replace(path)


def file_defs(task_id: str, path: str):
    """(src exists, defs or None) for a base file, cached on disk (opening the snapshot tgz is the slow part)."""
    global _defs_cache
    if _defs_cache is None:
        try:
            _defs_cache = json.loads(DEFS_CACHE.read_text())
        except (OSError, ValueError):
            _defs_cache = {}
        atexit.register(_save)
    key = f"{task_id}:{path}"
    if key not in _defs_cache:
        src = base_file(task_id, path)
        d = _defs(src) if src is not None else None
        _defs_cache[key] = "missing" if src is None else "unparsable" if d is None else [list(x) for x in d]
    v = _defs_cache[key]
    return (v != "missing"), (v if isinstance(v, list) else None)


def changed_targets(task_id: str, patch: str) -> dict[str, list[str]]:
    """Cached on disk by (task, patch hash): reading base files out of the snapshot tgz is slow."""
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(CACHE.read_text())
        except (OSError, ValueError):
            _cache = {}
        atexit.register(_save)
    key = task_id + ":" + hashlib.sha1(patch.encode()).hexdigest()
    if key not in _cache:
        _cache[key] = _changed_targets(task_id, patch)
    return _cache[key]


def _changed_targets(task_id: str, patch: str) -> dict[str, list[str]]:
    res: dict[str, list[str]] = {}
    for path, lines in parse_diff(patch).items():
        if is_test(path):
            continue
        if not path.endswith(".py"):
            res[path] = []
            continue
        exists, defs = file_defs(task_id, path)
        names = set()
        for ln in lines:
            best = None
            for s, e, n, d in defs or []:
                if s <= ln <= e and (best is None or d > best[1]):
                    best = (n, d)
            names.add(best[0] if best else ("<module>" if exists else "<new file>"))
        res[path] = sorted(names)
    return res
