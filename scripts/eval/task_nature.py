#!/usr/bin/env python3
"""Stage 1 of the evaluation pipeline: the nature of each task, independent of any agent.
(Stages 2-4, localization / edit / validation, are per run: scripts/eval/stages.py.)

usage: python3 scripts/eval/task_nature.py [--print]
  Writes task_lists/task_nature.csv (one row per task) and prints the distribution. run_summary.py embeds the rows.

Everything here is computed from the task itself (problem statement, gold patch, test patch), the validity check
(task_lists/task_validity.csv) and the grader baseline. No model judgement: each column is a rule you can read below.

 A. Solvable?
   gradeable   yes  = gold passes and the empty patch fails with corrected deps (valid112)
               free = the empty patch already passes (nothing to solve)
               no   = the harness can't grade it (network, pytest flags, Python 3.13); see why
   targets     tests that fail on the base code and pass with the gold patch (what a fix must turn green)
   guards      tests in the grader's files that already pass on base (what a regression could turn red;
               0 = the grader can't see a regression for this task)
   gold_files / gold_funcs / gold_lines   size of the reference fix (docs/examples and tests excluded)
   gold_new    gold files that don't exist on base (the fix creates them)
   hidden      names the tests use that the fix must introduce (new def / class / CONSTANT / module) and that the
               problem statement never mentions: the tests can't pass unless the agent guesses these names
   hidden_str  message-like string literals (12+ chars with a space) that the gold patch adds, the tests check,
               and the statement doesn't contain: the exact wording has to be guessed
   solvable    yes | hidden (gradeable, but needs hidden names or strings) | free | no
 B. Clear explanation?
   kind        bug | feature | docs | deps | refactor | other (from the title's gitmoji / keywords)
   words       words of the statement after removing the PR template (HTML comments, checklists, template
               headings, a repeated title)
   link_only   the statement points at an issue / PR / discussion and has under 25 words of its own
   names_file / names_func   the statement names a gold file (path or file name) / a gold function or class
   names_ident code identifiers in the statement (backticked or snake/Camel/dotted tokens) that occur in the lines
               the gold patch changes
   clarity     0 title or link only (under 25 words)
               1 describes the change in words, names nothing in the code to change
               2 also names code that the gold patch touches (file, function or identifier)
               3 also shows an example or an error (code block or traceback)
 C. Reproducible example?
   code_blocks fenced code blocks; py_example = one of them looks like runnable Python (import / def / call / >>>)
   error_text  a traceback or an exception name (SomethingError / Exception / Warning) appears
   example     none | error (error text only) | code (code block, not runnable Python) | python
   ex_kind     the example an agent could run to reproduce the problem (scripts/eval/repro.py):
               runnable = a Python block that parses and imports the repository's package; partial = Python
               snippets only; none.  ex_lines = its significant lines; ex_net = 1 when it calls another host
               (it cannot run in the offline sandbox as written).  Whether a run exercised it: ex_run in stages.py
 D. A reader's judgement (task_lists/task_judge.csv, written once by scripts/eval/judge.py with a model as the
    judge; rubric in that file; empty when the csv is missing)
   judge_explains 0-3   nothing / vague / clear / precise, from the statement alone
   judge_repro 0-2      no example / a scenario in words or a partial snippet / runnable or exact input -> output
   judge_locates 0-2    names no code / names something to search for / names the file, function or class
   judge_sufficient 0-3 with the gold patch and the hidden tests in view: could a fix written from the statement
                        pass them?  no / unlikely / likely / yes;  judge_missing, judge_why = its reasons
 suite_tests = tests of the repo's whole suite that pass on base and with the gold patch (scripts/eval/fullsuite/;
               '' when not run)
"""
from __future__ import annotations

import csv
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import metrics  # noqa: E402
import repro  # noqa: E402
from patch_targets import base_file, is_test, parse_diff  # noqa: E402

OUT = ROOT / "task_lists" / "task_nature.csv"
COLS = ["task", "repo", "solvable", "gradeable", "why", "targets", "guards", "gold_files", "gold_funcs", "gold_lines",
        "gold_new", "hidden", "hidden_str", "kind", "words", "link_only", "names_file", "names_func", "names_ident",
        "clarity", "code_blocks", "py_example", "error_text", "example", "ex_kind", "ex_lines", "ex_net", "suite_tests",
        "judge_explains",
        "judge_repro", "judge_locates", "judge_sufficient", "judge_missing", "judge_why", "title"]
JUDGE = ROOT / "task_lists" / "task_judge.csv"

GITMOJI = [("🐛", "bug"), ("🚑", "bug"), ("✏", "docs"), ("📝", "docs"), ("🌐", "docs"), ("✨", "feature"),
           ("⬆", "deps"), ("📌", "deps"), ("➕", "deps"), ("➖", "deps"), ("♻", "refactor"), ("🔥", "refactor"),
           ("🎨", "refactor"), ("⚡", "refactor"), ("🗑", "refactor"), ("🚸", "feature"), ("🔒", "bug"),
           ("👷", "other"), ("🔧", "other"), ("✅", "other"), ("🔨", "other")]
KEYWORDS = [(r"\b(fix|fixes|fixed|bug|crash|regression|incorrect|wrong|broken)\b", "bug"),
            (r"\b(doc|docs|documentation|typo|docstring|readme)\b", "docs"),
            (r"\b(upgrade|bump|drop support|dependenc\w+|pin)\b", "deps"),
            (r"\b(refactor|simplif\w+|cleanup|clean up|remove|deprecat\w+|rename)\b", "refactor"),
            (r"\b(add|adds|added|support|allow|implement|new|enable|introduce)\b", "feature")]
TEMPLATE_LINES = re.compile(
    r"^\s*(#+\s*(type of changes?|checklist|description|pull request|summary)\s*$|[-*]\s*\[[ xX]\]"
    r"|please (describe|start with)|once a team member|obvious typo fixes|if this fixes a bug, please link)", re.I)
LINK = re.compile(r"https?://\S+|(?<![\w/])#\d+\b")
IDENT = re.compile(r"`([^`\n]+)`|\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+|[a-z]+_[a-z_0-9]+|[A-Z][a-z0-9]+[A-Z]\w*)\b")
ERROR_TEXT = re.compile(r"Traceback \(most recent call last\)|\b[A-Z]\w*(Error|Exception|Warning)\b")
PY_HINT = re.compile(r"^\s*(import |from \w[\w.]* import |def |class |>>> |\w[\w.]*\(.*\)\s*$|@\w)", re.M)
STRING = re.compile(r"""(?:"((?:[^"\\\n]|\\.){12,})"|'((?:[^'\\\n]|\\.){12,})')""")


def body_text(ps: str) -> tuple[str, str]:
    """(title, the statement without the PR template and without a repeated title)"""
    ps = ps.replace("\r\n", "\n")
    title = ps.split("\n", 1)[0].strip()
    rest = ps.split("\n", 1)[1] if "\n" in ps else ""
    rest = re.sub(r"<!--.*?-->", "", rest, flags=re.S)
    lines = [l for l in rest.split("\n") if not TEMPLATE_LINES.search(l) and l.strip() != title]
    return title, "\n".join(lines).strip()


def kind_of(title: str) -> str:
    for emoji, k in GITMOJI:
        if emoji in title[:4]:
            return k
    for rx, k in KEYWORDS:
        if re.search(rx, title, re.I):
            return k
    return "other"


def added_lines(patch: str, want=lambda p: True) -> dict[str, list[str]]:
    """{path: added lines} of a unified diff"""
    out, cur = {}, None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            cur = re.sub(r"^b/", "", line[4:].split("\t")[0])
            if not want(cur):
                cur = None
            else:
                out.setdefault(cur, [])
        elif line.startswith("--- "):
            continue
        elif cur is not None and line.startswith("+"):
            out[cur].append(line[1:])
    return out


def changed_text(patch: str, paths: set) -> str:
    """added + removed lines of the given files, for 'does the statement name something the fix touches'"""
    out, cur = [], None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            cur = re.sub(r"^b/", "", line[4:].split("\t")[0])
        elif line.startswith("--- "):
            continue
        elif cur in paths and line[:1] in "+-":
            out.append(line[1:])
    return "\n".join(out)


def hidden_names(tid: str, t: dict, core: dict, statement: str) -> tuple[list[str], list[str]]:
    """(new names the tests need, exact strings the tests check) that the statement doesn't give"""
    src_added = added_lines(t["patch"], lambda p: p in core)
    test_added = "\n".join(l for ls in added_lines(t["test_patch"]).values() for l in ls)
    names = set()
    for path, lines in src_added.items():
        base = base_file(tid, path)
        if base is None and path.endswith(".py"):
            names.add(Path(path).stem)                       # a new module the tests may import
        for l in lines:
            m = re.match(r"\s*(?:async\s+)?def\s+(\w+)|\s*class\s+(\w+)|([A-Z][A-Z0-9_]{2,})\s*(?::[^=]+)?=", l)
            if not m:
                continue
            n = m.group(1) or m.group(2) or m.group(3)
            if n.startswith("__") or (base is not None and re.search(rf"\b{re.escape(n)}\b", base)):
                continue                                     # already exists in the file: not new
            names.add(n)
    word = lambda n, text: re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", text) is not None
    hidden = sorted(n for n in names if word(n, test_added) and not word(n, statement))
    strings = set()
    for lines in src_added.values():
        for l in lines:
            for m in STRING.finditer(l):
                s = m.group(1) or m.group(2)
                if " " in s and "{" not in s and s in test_added and s not in statement:
                    strings.add(s)
    return hidden, sorted(strings)


def judge_rows() -> dict[str, dict]:
    if not JUDGE.exists():
        return {}
    with open(JUDGE) as f:
        return {r["task"]: r for r in csv.DictReader(f)}


def nature(tid: str, validity: dict, valid112: set, judge: dict) -> dict:
    t = metrics.tasks()[tid]
    ps = t["problem_statement"]
    title, body = body_text(ps)
    core, glines = metrics.gold_core(tid)
    core = {p: f for p, f in core.items() if not is_test(p)}
    funcs = {(p, f) for p, fs in core.items() for f in fs if f not in ("<module>", "<new file>")}
    gold_new = [p for p in core if base_file(tid, p) is None]

    # A. solvable
    v = validity.get(tid, {})
    verdict = v.get("verdict", "")
    if tid in valid112:
        gradeable, why = "yes", ""
    elif "empty" in verdict.lower():
        gradeable, why = "free", "the empty patch passes"
    else:
        gradeable, why = "no", re.sub(r"^C: not gradeable \(|\)$", "", verdict)
    base, gold = metrics.baseline("fixed").get(tid) or (None, None)
    targets = guards = ""
    if base is not None and gold is not None:
        if base[2]:      # the base run crashed (no per-test names): every gold pass is a target
            targets, guards = gold[1].get("passed", 0), 0
        else:
            targets = sum(1 for x in base[0] if not metrics._fails(x, gold[0]))
            guards = base[1].get("passed", 0)
    hidden, hidden_str = hidden_names(tid, t, core, ps)
    solvable = gradeable if gradeable != "yes" else "hidden" if hidden or hidden_str else "yes"

    # B. clear explanation
    words = len(re.findall(r"\w+", LINK.sub("", body)))
    link_only = int(bool(LINK.search(ps)) and words < 25)
    low = ps.lower()
    names_file = int(any(p.lower() in low or (len(Path(p).name) > 6 and Path(p).name.lower() in low) for p in core))
    fn_names = {f.split(".")[-1] for _, f in funcs} | {f.split(".")[0] for _, f in funcs}
    names_func = int(any(len(n) > 3 and re.search(rf"(?<![\w]){re.escape(n)}(?![\w])", ps) for n in fn_names))
    touched = changed_text(t["patch"], set(core))
    idents = set()
    for m in IDENT.finditer(ps):
        for tok in re.findall(r"[A-Za-z_]\w{3,}", m.group(1) or m.group(2)):
            if re.search(rf"(?<![\w]){re.escape(tok)}(?![\w])", touched):
                idents.add(tok)
    blocks = re.findall(r"```(.*?)(?:```|\Z)", ps, re.S)       # a fence that is never closed still shows code
    py_example = int(any(PY_HINT.search(b) for b in blocks))
    error_text = int(bool(ERROR_TEXT.search(ps)))
    names_code = bool(names_file or names_func or idents)
    clarity = 0 if words < 25 else 1 if not names_code else 3 if blocks or "Traceback" in ps else 2

    # C. reproducible example
    example = "python" if py_example else "code" if blocks else "error" if error_text else "none"
    j = judge.get(tid, {})
    num = lambda k: int(j[k]) if j.get(k, "") != "" else ""
    suite = metrics.wide()["base"].get(tid, {}).get("kept", "")
    return dict(
        **repro.task_cols(t), suite_tests=suite, judge_explains=num("explains"), judge_repro=num("repro"), judge_locates=num("locates"),
        judge_sufficient=num("sufficient"), judge_missing=j.get("missing", ""), judge_why=j.get("why", ""),
        task=tid, repo=t["repo"].split("/")[-1], solvable=solvable, gradeable=gradeable, why=why, targets=targets,
        guards=guards, gold_files=len(core), gold_funcs=len(funcs),
        gold_lines=sum(len(glines.get(p, [])) for p in core), gold_new=len(gold_new),
        hidden=" ".join(hidden), hidden_str=" | ".join(s[:60] for s in hidden_str[:3]), kind=kind_of(title),
        words=words, link_only=link_only, names_file=names_file, names_func=names_func,
        names_ident=" ".join(sorted(idents)[:8]), clarity=clarity, code_blocks=len(blocks), py_example=py_example,
        error_text=error_text, example=example, title=title[:90])


_rows = None


def all_nature() -> dict[str, dict]:
    """{task: row}; computed once per process (reads gold files out of the snapshots, cached by patch_targets)."""
    global _rows
    if _rows is None:
        with open(ROOT / "task_lists" / "task_validity.csv") as f:
            validity = {r["instance_id"]: r for r in csv.DictReader(f)}
        valid112 = metrics.read_list("gradeable_correct_deps.txt")
        judge = judge_rows()
        _rows = {tid: nature(tid, validity, valid112, judge) for tid in metrics.tasks()}
    return _rows


def write_csv(rows: dict[str, dict]):
    tmp = OUT.with_name(f".{OUT.name}.tmp")
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for tid in sorted(rows, key=lambda x: (x.rsplit("_", 1)[0], int(x.rsplit("_", 1)[1]))):
            w.writerow(rows[tid])
    tmp.replace(OUT)


def main():
    rows = all_nature()
    write_csv(rows)
    n = len(rows)
    print(f"wrote {OUT.relative_to(ROOT)} ({n} tasks)")
    for col in ("solvable", "gradeable", "kind", "clarity", "example", "ex_kind", "judge_explains", "judge_repro",
                "judge_sufficient"):
        c = Counter(str(r[col]) for r in rows.values())
        print(f"  {col:10s} " + ", ".join(f"{k} {v}" for k, v in sorted(c.items(), key=lambda kv: -kv[1])))
    for col in ("link_only", "names_file", "names_func", "py_example", "error_text"):
        print(f"  {col:10s} {sum(int(r[col]) for r in rows.values())}/{n}")
    print(f"  names_ident (any) {sum(bool(r['names_ident']) for r in rows.values())}/{n}")
    print(f"  no guard tests    {sum(r['guards'] == 0 for r in rows.values())}/{n}")
    if "--print" in sys.argv:
        for r in rows.values():
            print(r)


if __name__ == "__main__":
    main()
