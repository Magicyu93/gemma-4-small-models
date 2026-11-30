#!/usr/bin/env python3
"""The statement's example: when a task gives a reproducing example, does the agent run it?
(Part of the evaluation pipeline: task_nature.py stores the task columns, stages.py the run columns, both shown in
results/run_summary.html. scripts/eval/README.md maps the folder.)

This measures one behaviour: the statement contains a runnable example, and the agent runs THAT example. It is not
a score for reproduction tests the agent writes itself; those are only reported as "adapted" so they are not
mistaken for running the example.

usage: python3 scripts/eval/repro.py [--set valid112|valid47|all] [--runs REGEX] [--tasks] [--matches]
  Prints the review over every run in results/ (fixed-env full runs first): on the tasks whose statement gives a
  runnable example, how often the agent ran it as given (before the first edit / only after), ran only an
  adaptation, or ran nothing like it.
  --tasks    one line per example task, counted over the full 129-task runs
  --matches  every (run, task) where code the agent ran contains part of the example, with the share of its lines
             (to check the thresholds by eye)

 A. The task (independent of any run): the example in the statement
   Python blocks = fenced code blocks tagged py / python / py3 / pycon or untagged, that look like Python and are
   not a traceback. A fence that is opened and never closed still counts (requests_7315).
   ex_kind   runnable  a block that parses as Python and imports the repository's package (fastapi, rich,
                       requests ...): it can be pasted into a file and run. These are the tasks the metric counts
             partial   Python snippets only (no import of the package, or it doesn't parse): the agent would have
                       to complete it first, so it is reported apart
             none      no Python block
   ex_lines  significant lines of the example (no blank lines, comments, imports or lone brackets)
   ex_net    1 = the example calls an http(s) URL on another host: it cannot run in the offline sandbox as written
   The example text compared with the agent's code = the runnable blocks when there are any, else all Python blocks.
   Whether the example, run as given, shows the problem on the base code has not been measured.

 B. The run: did the agent run it
   "Code the agent ran" for a check (stages.check_kind: suite / script / tool, checks that never started excluded)
   = the command itself (python -c, a heredoc) + the content of every file the agent wrote earlier that the call
   names (write_file, cat > F <<EOF, an edit_file on a test file); for a run of existing tests, files that its
   output names count too. Only the agent's own Python files count (under /tmp, test files, new top-level scripts),
   never its edits of the repository's source. A runner that names no file (the check.py / verify.py / repro.py
   skill scripts, /tmp/trace.py, the `probe` and `repro` commands) runs the agent's own files, so all of those count for it.
   ex_sim     the largest share (0-100) of the example's significant lines found in one piece of code the agent
              ran (whitespace, quote style, backslashes and trailing comments ignored); '' without an example
   ex_run     ''       the statement has no Python example
              first    the example was run AS GIVEN (ex_sim >= SAME_MIN = 80: the example with small changes;
                       lines added around it, such as a call, a print or asserts, don't matter) before the first
                       edit attempt on a source file
              late     run as given, but only after the first edit attempt
              adapted  never run as given; the agent only ran code of its own that borrows from it (at least
                       ADAPT_MIN = 50 percent of its lines, or of its distinctive names and string literals, with
                       MIN_HITS matches; names every script of the repository uses, such as FastAPI or app, don't
                       count). In the traces these are rewrites: renamed tests, changed models, mocks
              never    nothing the agent ran contains the example
              The 80 cut-off: over all runs the shares fall in two groups, 80-100 (the example, lightly edited)
              and 73 or less (rewrites); checked by eye 2026-11-24 with --matches.
   ex_verdict verdict of the first check that ran the example as given: red (error, traceback, failed assert: the
              problem showed) | ran (exit 0, nothing said) | green
   pre_kinds  kinds of the checks before the first edit attempt, any task (suite+script+tool; '' = none)
   pre_red    1 = one of them was red (general context only; not part of the example metric)
"""
from __future__ import annotations

import ast
import builtins
import json
import keyword
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from patch_targets import is_test  # noqa: E402

SAME_MIN = 80         # percent of the example's lines that must be in the code for "ran the example as given"
ADAPT_MIN = 50        # percent of its lines, or of its distinctive names and strings, for "ran an adaptation"
MIN_HITS = 2          # matched lines or tokens an adaptation needs (1 when the example only has 1)
COLS = ["ex_run", "ex_sim", "ex_verdict", "pre_kinds", "pre_red"]
TASK_COLS = ["ex_kind", "ex_lines", "ex_net"]

FENCE = re.compile(r"```([^\n`]*)\n(.*?)(```|\Z)", re.S)
PY_TAG = re.compile(r"^(py|python|py3|python3|pycon|ipython)?$", re.I)
PY_HINT = re.compile(r"^\s*(import \w|from \w[\w.]* import |def \w|class \w|>>> |@\w|\w[\w.\[\]'\"]*\s*=\s*\S|\w[\w.]*\(.*\)\s*$)", re.M)
TRACEBACK = re.compile(r"Traceback \(most recent call last\)|^\s*File \"[^\"]+\", line \d+|^[\w./-]+\.py:\d+: in ", re.M)
COMMENT = re.compile(r"(^|\s)#(?![^'\"]*['\"]\s*[,)\]}]).*$")
IMPORT = re.compile(r"^(import\s+\w|from\s+[\w.]+\s+import\b)")
NAME = re.compile(r"[A-Za-z_]\w{2,}")
STRING = re.compile(r"""(?:"((?:[^"\\\n]|\\.){3,})"|'((?:[^'\\\n]|\\.){3,})')""")
URL = re.compile(r"https?://(?!127\.0\.0\.1|localhost|0\.0\.0\.0|testserver|example\.(?:com|org))[\w.-]+")
NET_CALL = re.compile(r"\b(requests|httpx|urllib|aiohttp)\b")
HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")
SCRATCH = re.compile(r"(?:^|/)(test_|repro|reproduce|check_|verify_|debug|issue|demo|example|tmp)[^/]*$", re.I)
# names that say nothing about one example: Python itself and what every script written for these repositories has
GENERIC = set(keyword.kwlist) | set(dir(builtins)) | {
    "self", "cls", "args", "kwargs", "main", "__name__", "__main__", "import", "typing", "Any", "Optional", "List",
    "Dict", "Union", "Annotated", "app", "FastAPI", "fastapi", "rich", "requests", "httpx", "pydantic", "BaseModel",
    "async", "await", "get", "post", "return", "data", "test", "client", "TestClient", "testclient", "response",
    "resp", "status_code", "json", "print", "assert", "Console", "console", "name", "value", "result", "default",
    "url", "file", "path", "text", "key", "item", "items", "foo", "bar", "Depends", "Response", "Request", "endpoint"}


# ----------------------------------------------------------------------------------------------- the task

def norm(text: str) -> str:
    """for containment tests: no whitespace, one quote style, no backslashes (python -c "..." escapes quotes)"""
    return re.sub(r"\s+", "", text.replace("\\n", "\n").replace("\\", "").replace("'", '"'))


def sig_lines(code: str) -> list[str]:
    """normalized significant lines: no blanks, comments, imports, prompts or lone brackets"""
    out = []
    for raw in code.split("\n"):
        l = re.sub(r"^\s*(>>>|\.\.\.)\s?", "", raw)
        l = COMMENT.sub("", l).strip()
        if not l or IMPORT.match(l):
            continue
        n = norm(l)
        if len(n) >= 6 and n not in out:
            out.append(n)
    return out


def tokens(code: str, pkg: str = "") -> set[str]:
    """distinctive names and string literals of a piece of code"""
    code = "\n".join(COMMENT.sub("", l) for l in code.split("\n"))
    out = {m.group(1) or m.group(2) for m in STRING.finditer(code)}
    out |= {n for n in NAME.findall(STRING.sub(" ", code)) if n not in GENERIC and n != pkg}
    return {norm(t) for t in out if len(norm(t)) >= 3}


def dedent_prompts(block: str) -> str:
    lines = block.split("\n")
    if any(l.lstrip().startswith(">>>") for l in lines):       # a doctest: keep the input lines
        lines = [re.sub(r"^\s*(>>>|\.\.\.)\s?", "", l) for l in lines if re.match(r"\s*(>>>|\.\.\.)", l)]
    pad = min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0)
    return "\n".join(l[pad:] for l in lines)


def parses(code: str) -> bool:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return False
    return len(tree.body) >= 1


def imports_pkg(code: str, pkg: str) -> bool:
    return bool(pkg) and re.search(rf"^\s*(import\s+{re.escape(pkg)}\b|from\s+{re.escape(pkg)}[\w.]*\s+import\b)",
                                   code, re.M) is not None


def python_blocks(statement: str) -> list[str]:
    out = []
    for tag, body, close in FENCE.findall(statement.replace("\r\n", "\n")):
        tag = tag.strip()
        if not PY_TAG.match(tag) or not body.strip() or TRACEBACK.search(body):
            continue
        code = dedent_prompts(body)
        if not close:                 # a fence that is never closed runs into the prose after it: keep what parses
            lines = code.rstrip().split("\n")
            while len(lines) > 1 and (not parses("\n".join(lines))
                                      or not re.search(r"[=(\[{:]", COMMENT.sub("", lines[-1]))):
                lines.pop()               # "Fixes #6711" parses as a name and a comment, but it is not code
            code = "\n".join(lines)
        if tag or PY_HINT.search(code):
            out.append(code)
    return out


_examples: dict[str, dict] = {}


def example(task: dict) -> dict:
    """the example in a task's statement: kind (runnable | partial | none), code (what a run is compared with),
    lines, toks, net"""
    tid = task["instance_id"]
    if tid in _examples:
        return _examples[tid]
    pkg = task["repo"].split("/")[-1].lower()
    blocks = python_blocks(task["problem_statement"])
    runnable = [b for b in blocks if parses(b) and imports_pkg(b, pkg)]
    kind = "runnable" if runnable else "partial" if blocks else "none"
    code = "\n".join(runnable or blocks)
    bare = "\n".join(COMMENT.sub("", l) for l in code.split("\n"))
    ex = dict(kind=kind, code=code, pkg=pkg, lines=sig_lines(code), toks=tokens(code, pkg),
              net=int(bool(URL.search(bare) and NET_CALL.search(bare))))
    _examples[tid] = ex
    return ex


def task_cols(task: dict) -> dict:
    ex = example(task)
    return dict(ex_kind=ex["kind"], ex_lines=len(ex["lines"]) if ex["kind"] != "none" else "",
                ex_net=ex["net"] if ex["kind"] != "none" else "")


# ----------------------------------------------------------------------------------------------- the run

def similarity(ex: dict, code: str) -> tuple[int, bool]:
    """(percent of the example's lines found in a piece of code the agent ran, the code is at least an adaptation
    of the example)"""
    if not code.strip() or not (ex["lines"] or ex["toks"]):
        return 0, False
    n = norm("\n".join(COMMENT.sub("", l) for l in code.split("\n")))
    lines = round(100 * sum(1 for x in ex["lines"] if x in n) / len(ex["lines"])) if ex["lines"] else 0
    adapted = False
    for part in (ex["lines"], ex["toks"]):
        hits = sum(1 for x in part if x in n)
        adapted |= bool(part) and 100 * hits / len(part) >= ADAPT_MIN and hits >= min(MIN_HITS, len(part))
    return lines, adapted


def norm_path(p) -> str:
    return re.sub(r"^(/workspace/|\./)+", "", str(p or "").strip().strip("'\""))


def written(c) -> tuple[str, str] | None:
    """(path, content) when a call writes a file whose content the agent chose, else None"""
    a = c.args
    if c.tool in ("write_file", "create_file", "edit_file"):
        path = norm_path(a.get("filepath") or a.get("file_path") or a.get("path") or a.get("file"))
        text = a.get("content") if c.tool != "edit_file" else a.get("new_string") or a.get("new_str")
        return (path, str(text or "")) if path else None
    if c.tool != "run_command":
        return None
    cmd = c.command
    first = cmd.strip().split("\n", 1)[0]
    if re.match(r"\s*repro\b", first):                # v19: repro <<'EOF' saves its stdin to /tmp/repro.py and runs it
        return ("/tmp/repro.py", cmd) if HEREDOC.search(first) else None
    if re.match(r"\s*python3?\b", first):
        return None                                   # python - <<EOF runs the code, it writes nothing
    m = re.search(r"(?:>>?|\btee(?:\s+-a)?)\s*([\w./-]+)", first)
    if not m or m.group(1) in ("/dev/null",) or not (HEREDOC.search(first) or re.match(r"\s*(echo|printf)\b", first)):
        return None
    return norm_path(m.group(1)), cmd


def scratch(path: str) -> bool:
    """a Python file of the agent's own (a repro, a test), not a source file of the repository"""
    return path.endswith(".py") and (path.startswith("/tmp/") or is_test(path) or bool(SCRATCH.search(path))
                                     or "/" not in path)


def names(path: str, blob: str) -> bool:
    """the text of a call (or its output) names this file: the path, or the bare file name as a word"""
    return path in blob or re.search(rf"(?<![\w./-]){re.escape(Path(path).name)}(?![\w-])", blob) is not None


def task_repro(task: dict, calls: list, checks: list, first_try: int | None) -> dict:
    """checks = stages' [(call index, kind, call, verdict)] of checks that started; first_try = index of the first
    edit attempt on a source file (None = never edited)."""
    ex = example(task)
    before = [x for x in checks if first_try is None or x[0] < first_try]
    pre_kinds = "+".join(sorted({k for _, k, _, _ in before}))
    pre_red = int(any(v == "red" for _, _, _, v in before))
    if ex["kind"] == "none":
        return dict(ex_run="", ex_sim="", ex_verdict="", pre_kinds=pre_kinds, pre_red=pre_red)
    files: dict[str, str] = {}                       # the agent's own Python files: path -> content
    by_index = {i: (k, v) for i, k, _, v in checks}
    best, ran, verdict = 0, "never", ""
    for i, c in enumerate(calls):
        w = written(c)
        if w and scratch(w[0]):
            files[w[0]] = (files.get(w[0], "") + "\n" + w[1]) if c.tool == "edit_file" else w[1]
        if i not in by_index or (w and c.tool != "run_command"):
            continue
        kind, v = by_index[i]
        out = c.peer.content if c.peer else ""
        blob = c.command + "\n" + json.dumps(c.args) + ("\n" + out if kind == "suite" else "")
        named = [p for p in files if names(p, blob)]
        code = c.command + "\n" + "\n".join(files[p] for p in named)
        if not named and (kind == "tool" or c.tool == "run_skill_script"
                          or re.search(r"python3?\s+/tmp/\S+\.py|^\s*(probe|repro)\b", c.command)):
            code += "\n" + "\n".join(files.values())           # a runner of the agent's own files
        sim, adapted = similarity(ex, code)
        best = max(best, sim)
        if sim >= SAME_MIN and ran not in ("first", "late"):      # the example itself: when was it first run
            ran, verdict = ("first" if first_try is None or i < first_try else "late"), v
        elif adapted and ran == "never":
            ran = "adapted"
    return dict(ex_run=ran, ex_sim=best, ex_verdict=verdict, pre_kinds=pre_kinds, pre_red=pre_red)


# ----------------------------------------------------------------------------------------------- review (CLI)

def main(argv):
    import metrics
    set_name, rx, show_tasks, show_matches, i = "valid112", None, False, False, 0
    while i < len(argv):
        if argv[i] == "--set":
            set_name, i = argv[i + 1], i + 2
        elif argv[i] == "--runs":
            rx, i = re.compile(argv[i + 1]), i + 2
        else:
            show_tasks |= argv[i] == "--tasks"
            show_matches |= argv[i] == "--matches"
            i += 1
    allowed = None if set_name == "all" else metrics.read_list(
        {"valid112": "gradeable_correct_deps.txt", "valid47": "valid47.txt"}[set_name])
    tasks = {t: v for t, v in metrics.tasks().items() if allowed is None or t in allowed}
    exs = {t: example(v) for t, v in tasks.items()}
    kinds = Counter(e["kind"] for e in exs.values())
    print(f"set {set_name}: {len(tasks)} tasks; example in the statement: runnable {kinds['runnable']}, "
          f"partial {kinds['partial']}, none {kinds['none']}")
    for t, e in sorted(exs.items()):
        if e["kind"] != "none":
            print(f"  {t:16s} {e['kind']:9s} lines {len(e['lines']):3d} tokens {len(e['toks']):3d}"
                  + ("  needs the network" if e["net"] else ""))
    runs = sorted(p for p in metrics.RES.iterdir() if p.is_dir() and metrics.result_files(p)
                  and (rx is None or rx.search(p.name)))
    runs.sort(key=lambda p: (metrics.run_env(p) != "fixed", "129" not in p.name, p.name))
    per_task = {t: Counter() for t, e in exs.items() if e["kind"] != "none"}
    print(f"\n{'run':34s} | runnable example given: ran it as given    not run        resolved        | snippet only")
    print(f"{'':34s} | tasks  ran  (first late)   adapted never   ran / not ran   | tasks ran adapted never")
    for run in runs:
        m = {t: r for t, r in metrics.run_metrics(run).items() if t in tasks}
        if not m:
            continue
        cell = []
        for kind in ("runnable", "partial"):
            R = [r for t, r in m.items() if exs[t]["kind"] == kind]
            c = Counter(r["ex_run"] for r in R)
            ran = [r for r in R if r["ex_run"] in ("first", "late")]
            cell.append((len(R), c, len(ran), sum(r["label"] == "OK" for r in ran),
                         sum(r["label"] == "OK" for r in R if r["ex_run"] not in ("first", "late"))))
        for t, r in m.items():
            if t in per_task and "129" in run.name:
                per_task[t][r["ex_run"]] += 1
            if show_matches and r["ex_sim"] not in ("", 0):
                print(f"    match {run.name:30s} {t:16s} lines {r['ex_sim']:3d}% {r['ex_run']:8s} {r['ex_verdict']}")
        (n, c, ran, ok_ran, ok_not), (pn, pc, pran, _, _) = cell
        print(f"{run.name:34s} | {n:5d} {ran:4d}  ({c['first']:5d} {c['late']:4d})   {c['adapted']:7d} {c['never']:5d}"
              f"   {ok_ran:2d}/{ran:<2d} {ok_not:3d}/{n - ran:<2d}      | {pn:5d} {pran:3d} {pc['adapted']:7d} {pc['never']:5d}")
    if show_tasks:
        print("\nper example task, over the full 129-task runs: first / late / adapted / never")
        for t, c in sorted(per_task.items()):
            print(f"  {t:16s} {exs[t]['kind']:9s} {c['first']:3d} / {c['late']:3d} / {c['adapted']:3d} / {c['never']:3d}")


if __name__ == "__main__":
    main(sys.argv[1:])
