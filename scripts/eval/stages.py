"""Stages 2-4 of the evaluation pipeline, per task of a run: localization, edit, validation.
(Stage 1, the nature of the task, is scripts/eval/task_nature.py. metrics.py calls task_stages() and stores the
columns with its own; run_summary.py shows them.)

Every stage is measured at three levels against the reference ("gold") patch, docs/examples and tests excluded:
  1 file      a gold file
  2 function  a gold function (innermost def/class around a gold changed line)
  3 lines     within LINE_SLACK lines of a gold changed line
A gold file the fix creates (not on base) has no function or line: using that path counts as level 3.

 2. Localization: did the agent find where to work? Two measurements, both from the trace, neither needs an
    edit to succeed:
      seen   the best level the tool results put in front of the model: output of any call that names a gold
             file is matched line by line against the base file ('' when every gold file is new).
      aim    the best level any edit ATTEMPT targeted, failed attempts included (edit_file's old_string located
             in the base file; `edit F A B` / `insert F A` line numbers; write_file / sed -i / cat > count as
             file level). aim_first = the level of the first attempt. aim_n = attempts on source files,
             aim_files = distinct files targeted, aim_gold = how many of them are gold files (precision).
 3. Edit: is the final patch in the right place, and right?
      p_level       level the submitted patch reaches (0 = it changes no gold file)
      p_gold_files / gold_files, p_gold_funcs / gold_funcs   recall: gold files / functions the patch changes
      p_files       source files the patch changes (precision = p_gold_files / p_files)
      gold_sim      % of the gold patch's added lines (removed lines when it adds none) that the patch also has
      (resolved, target tests fixed and broken tests are metrics.py's "solved" columns)
 4. Validation: does the agent check its work, and is its check right?
      A check = running code: suite (existing tests: pytest, the `tests` helper), script (its own repro /
      python -c / probe), tool (a check/verify/suite skill script). Verdict of a check: green (tests passed /
      PASS marker), red (failures, traceback, non-zero exit), ran (exit 0, nothing that says pass or fail).
      A check script's own "CHECK RESULT: PASS|FAIL" line wins over the test counts it lists.
      A check that never started (missing script, command not found) doesn't count.
      val_pre      checks before the first edit attempt (did it reproduce the problem first?)
      val_n        checks after the last successful edit ('' = no successful edit, nothing to validate)
      val_kinds    their kinds; val_last = verdict of the last one
      val_gold     1 = one of them ran a test file the grader uses ('' = the grader's files are all new)
      reg_checked  1 = existing tests ran after the last successful edit (suite, or a tool that ran the test
                   suite); reg_red = 1 when the last such run was red (for a check script: it reported tests
                   that pass without the change and fail with it)
      submitted    1 = submit_patch was called
      ex_run, ex_sim, ex_verdict, pre_kinds, pre_red   the statement's example (scripts/eval/repro.py): was it
                   run as given (first = before the first edit attempt / late), only adapted, or never ('' = the
                   statement has none); pre_* = what ran before the first edit
    The grader's truth to compare with: resolved, and broken (tests that pass on base and fail with the patch).
 stage = the first stage that failed (OK when resolved):
      HARNESS   the model never ran            RETRIEVE  no gold file was ever shown, aimed at or patched
      NO-EDIT   no edit attempt, no patch      LOCALIZE  edits never aimed at a gold function or gold lines
      APPLY     aimed at the right spot, the final patch doesn't change it (edits failed or were undone)
      FIX       the patch changes the right spot, the tests still fail      UNGRADED  right spot, no grader log
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import repro
from patch_targets import base_file, file_defs, is_test, parse_diff

LINE_SLACK = 3
STAGES = ["OK", "FIX", "APPLY", "LOCALIZE", "NO-EDIT", "RETRIEVE", "UNGRADED", "HARNESS"]
COLS = ["stage", "seen", "aim", "aim_first", "aim_n", "aim_files", "aim_gold", "p_level", "gold_files",
        "p_gold_files", "p_files", "gold_funcs", "p_gold_funcs", "gold_sim", "val_pre", "val_n", "val_kinds",
        "val_last", "val_gold", "reg_checked", "reg_red", "submitted"] + repro.COLS

NUM_PREFIX = re.compile(r"^\s*(?:line\s+)?\d+\s*[:|]\s?|^[\w./-]+[:-]\d+[:-]")   # ' 48: x', ' 547| x', 'a/b.py:12:x'
PATH_TOKEN = re.compile(r"[\w./-]+\.(?:py|pyi|toml|cfg|ini|txt|md|json|ya?ml|rst)\b")
SHELL_EDIT = re.compile(r"^\s*(edit|insert)\s+(\S+)\s+(\d+)(?:\s+(\d+))?")
SED_ADDR = re.compile(r"sed\s+-i\S*\s+(?:-e\s+)?['\"]?(\d+)(?:,(\d+))?[sdaic]")
PREAMBLE = re.compile(r"^\s*(?:cd\s+\S+\s*(?:&&|;)\s*|timeout\s+\d+\S*\s+|\w+=\S+\s+)*")
PYTEST = re.compile(r"^(?:python3?\s+-m\s+)?(?:pytest|py\.test|unittest|tox)\b|^python3?\s+-m\s+(?:pytest|unittest)\b"
                    r"|^\S*scripts/test\.sh\b|^make\s+test")
PY_RUN = re.compile(r"^python3?\s+(-c\b|-\s|-$|\S+\.py\b)")
NOT_A_CHECK = re.compile(r"(?:^|/)(find|show|setup|install)\.py$")
TOOL_SCRIPT = re.compile(r"check|verify|suite|test", re.I)
OWN_NAME = re.compile(r"(?:^|/)(test_|repro|reproduce|check_|verify_|debug|issue|demo|example|tmp)[^/]*$", re.I)
PYTEST_SUM = re.compile(r"\b\d+ (passed|failed|errors?)\b.* in [\d.]+s")
GREEN = re.compile(r"CHECK( RESULT)?: PASS|^PASS(ED)?\b|\b\d+ passed\b", re.M)
NOT_RUN = re.compile(r"command not found|can't open file|: No such file or directory|No changed source files yet"
                     r"|No module named pytest|Skill '[^']*' not found|SKILL_NOT_FOUND|RESULT: SKIPPED|^No example saved\.", re.M)
TOOL_RESULT = re.compile(r"(?:CHECK|VERIFY) RESULT: (PASS|FAIL)")      # the skill scripts' own verdict line
TOOL_SUITE = re.compile(r"FULL TEST SUITE \(\d+ passed")
TOOL_SUITE_RED = re.compile(r"\d+ test\(s\) that pass without your change fail with it")
RED = re.compile(r"\b[1-9]\d* (failed|errors?)\b|CHECK( RESULT)?: FAIL|Traceback \(most recent call last\)"
                 r"|NEW FAILURES|^FAILED\b|\bAssertionError\b", re.M)


# ----------------------------------------------------------------------------------------------- gold

class GoldFile:
    def __init__(self, tid: str, path: str, funcs: list[str], lines: list[int]):
        self.path, self.lines = path, sorted(set(lines))
        text = base_file(tid, path)
        self.exists = text is not None
        self.text = text or ""
        self.index: dict[str, list[int]] = {}      # stripped line text -> ordinals among non-blank lines
        self.lineno: list[int] = []                # ordinal -> line number
        for i, l in enumerate(self.text.split("\n"), 1):
            k = l.strip()
            if k:
                self.index.setdefault(k, []).append(len(self.lineno))
                self.lineno.append(i)
        _, defs = file_defs(tid, path) if path.endswith(".py") else (False, None)
        want = set(funcs) - {"<module>", "<new file>"}
        self.spans = [(s, e) for s, e, n, _ in defs or [] if n in want]

    def level(self, lines) -> int:
        """level of a set of line numbers in this file (None = lines unknown -> file level)"""
        if not self.exists:
            return 3
        if not lines:
            return 1
        if any(abs(a - g) <= LINE_SLACK for a in lines for g in self.lines):
            return 3
        if any(s <= a <= e for a in lines for s, e in self.spans):
            return 2
        return 1

    def match(self, text: str, strong: bool) -> set[int]:
        """Line numbers of this file that `text` shows. Each line of text is placed where it continues the longest
        run of adjacent file lines, so a block is not also counted at the other places that repeat a few of its
        lines (only places that repeat the whole run tie). A lone line counts only when `strong` (the call names
        this file's full path), it is unique in the file and at least 8 characters long; without `strong` a run
        needs 3 lines."""
        cands = []
        for raw in text.split("\n"):
            k = raw.strip()
            if not k:
                continue
            c = self.index.get(k)
            if c is None:
                k = NUM_PREFIX.sub("", raw, count=1).strip()
                c = self.index.get(k) if k else None
            cands.append((k, c or ()))
        n = len(cands)
        fwd = [dict() for _ in range(n)]     # ordinal -> length of the run ending at this line
        for i, (_, c) in enumerate(cands):
            prev = fwd[i - 1] if i else {}
            for o in c:
                fwd[i][o] = prev.get(o - 1, 0) + 1
        seen, nxt = set(), {}
        for i in range(n - 1, -1, -1):
            k, c = cands[i]
            cur = {o: nxt.get(o + 1, 0) + 1 for o in c}      # length of the run starting at this line
            if c:
                total = {o: fwd[i][o] + cur[o] - 1 for o in c}
                best = max(total.values())
                if best >= (2 if strong else 3) or (strong and len(c) == 1 and len(k) >= 8):
                    seen.update(self.lineno[o] for o in c if total[o] == best)
            nxt = cur
        return seen

    def locate(self, old: str, near=()):
        """Line numbers of an edit's old text in the base file, or None. Text that occurs in several places
        (repeated signatures, common lines) is resolved to the place closest to `near`, the lines of this file the
        model was shown last; without that it stays unknown."""
        if not self.exists or not old.strip():
            return None
        places, i = [], self.text.find(old)
        while i >= 0 and len(places) < 50:
            first = self.text.count("\n", 0, i) + 1
            places.append(set(range(first, first + old.rstrip("\n").count("\n") + 1)))
            i = self.text.find(old, i + 1)
        if not places:                                   # not verbatim: group the matching lines into places
            for n in sorted(self.match(old, True)):
                if places and n - max(places[-1]) <= 3:
                    places[-1].add(n)
                else:
                    places.append({n})
            if len(places) > 1:
                big = max(len(x) for x in places)
                if sum(len(x) == big for x in places) == 1 and big >= 2:
                    places = [x for x in places if len(x) == big]
        if len(places) == 1:
            return places[0]
        if not places or not near:
            return None
        dist = lambda x: min(abs(a - b) for a in x for b in near)
        return min(places, key=dist)


def gold_files(tid: str, gfuncs_by_file: dict, glines: dict) -> dict[str, GoldFile]:
    return {p: GoldFile(tid, p, f, glines.get(p, [])) for p, f in gfuncs_by_file.items() if not is_test(p)}


# ----------------------------------------------------------------------------------------------- trace helpers

def result_text(c) -> str:
    """every string in a call's result (content, stdout, stderr, diff, error message)"""
    if c.peer is None:
        return ""
    out = []

    def walk(x):
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    try:
        walk(json.loads(c.peer.content))
    except (ValueError, TypeError):
        out.append(c.peer.content)
    return "\n".join(dict.fromkeys(out))   # error_message often repeats details.stderr


def norm_path(p) -> str:
    p = str(p or "").strip().strip("'\"")
    p = re.sub(r"^(/workspace/|\./)+", "", p)
    return p


def edit_target(c, gold: dict[str, GoldFile], recent: dict | None = None):
    """(path, lines or None) an edit attempt aims at; path None when it can't be read from the call.
    recent = {gold path: lines the model was shown last}, to place old text that occurs more than once."""
    a = c.args
    if c.tool != "run_command":
        path = norm_path(a.get("filepath") or a.get("file_path") or a.get("path") or a.get("file"))
        if not path:
            return None, None
        g = gold.get(path)
        old = a.get("old_string") or a.get("old_str") or ""
        lines = g.locate(str(old), (recent or {}).get(path, ())) if g is not None and old else None
        if lines is None and g is not None and c.peer is not None:   # a successful edit returns its diff
            diff = c.peer.result_json().get("diff") or ""
            lines = set(next(iter(parse_diff(diff).values()), [])) or None
        return path, lines
    cmd = c.command
    m = SHELL_EDIT.match(cmd)
    if m:
        first = int(m.group(3))
        return norm_path(m.group(2)), set(range(first, int(m.group(4) or first) + 1))
    first_line = cmd.strip().split("\n", 1)[0]
    m = re.search(r"(?:>>?|tee(?:\s+-a)?)\s*([\w./-]+)", first_line)
    path = m.group(1) if m else None
    if path is None:
        m = re.search(r"open\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"][wa]", cmd)
        path = m.group(1) if m else None
    if path is None:
        toks = PATH_TOKEN.findall(first_line)
        path = toks[-1] if toks else None
    if path is None:
        return None, None
    m = SED_ADDR.search(first_line)
    lines = set(range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1)) if m else None
    return norm_path(path), lines


def check_kind(c, own: set):
    """None | suite | script | tool for one call (see the module docstring)"""
    if c.tool == "run_skill_script":
        name = " ".join(str(c.args.get(k, "")) for k in ("file_path", "script_path", "skill_name"))
        script = str(c.args.get("file_path") or c.args.get("script_path") or "")
        if NOT_A_CHECK.search(script):
            return None
        if "repro" in name or "probe" in name:
            return "script"
        return "tool" if TOOL_SCRIPT.search(name) else None
    if c.tool != "run_command":
        return None
    cmd = PREAMBLE.sub("", c.command.strip().split("\n", 1)[0])
    word = cmd.split(" ", 1)[0]
    if word == "tests":
        return "suite"
    if word in ("probe", "repro"):        # repro (v19): the statement's own example, saved and run by swe.py
        return "script"
    if PYTEST.match(cmd):
        targets = [norm_path(t.split("::")[0]) for t in cmd.split()[1:] if not t.startswith("-")]
        if any(t.startswith("/tmp/") or t in own for t in targets):
            return "script"
        return "suite"
    m = PY_RUN.match(cmd)
    if m:
        script = m.group(1)
        if script.endswith(".py"):
            if NOT_A_CHECK.search(script):
                return None
            if re.search(r"(?:^|/)scripts/(check|verify|suite|run_tests)\.py$", script):
                return "tool"
        elif re.search(r"open\([^)]*['\"][wa]['\"]", c.command):
            return None          # a python heredoc that writes a file is an edit, not a check
        return "script"
    if re.match(r"^\S*scripts/(check|verify|suite)\.py\b", cmd):
        return "tool"
    return None


def check_verdict(c) -> str:
    """green | red | ran, or '' when the check never started (missing script or command, nothing to test)"""
    out = result_text(c)
    if NOT_RUN.search(out):
        return ""
    m = re.search(r"=== WITH YOUR CHANGE: (.*)", out)          # v19 repro after an edit: its own comparison line
    if m:
        return ("green" if "no longer fails" in m.group(1) else
                "red" if re.search(r"STILL FAILS|fails differently|now FAILS", m.group(1)) else "ran")
    if "is no check" in out and "The issue's example" in out:   # example that cannot run here, or prints nothing
        return "ran"
    marks = TOOL_RESULT.findall(out)
    if marks:                    # a check script states its verdict; the tests it lists may fail on base too
        return "green" if marks[-1] == "PASS" else "red"
    if RED.search(out) or (c.peer is not None and c.peer.is_error):
        return "red"
    return "green" if GREEN.search(out) else "ran"


def suite_verdict(kind: str, c, verdict: str):
    """None when the check ran no existing tests, else green | red for those tests"""
    if kind == "suite":
        return "red" if verdict == "red" else "green"
    if kind == "tool":
        out = result_text(c)
        if TOOL_SUITE.search(out):
            return "red" if TOOL_SUITE_RED.search(out) else "green"
        if PYTEST_SUM.search(out):
            return "red" if verdict == "red" else "green"
    return None


def added(patch: str, want, sign: str = "+") -> set[str]:
    """stripped added (or removed) lines of the wanted files, trivial lines dropped"""
    out, cur = set(), None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            cur = re.sub(r"^b/", "", line[4:].split("\t")[0])
        elif line.startswith("--- "):
            continue
        elif cur is not None and want(cur) and line.startswith(sign):
            k = line[1:].strip()
            if len(k) >= 4:
                out.add(k)
    return out


# ----------------------------------------------------------------------------------------------- one task

def task_stages(tid: str, task: dict, gfuncs_by_file: dict, glines: dict, calls: list, kinds: list, failed: list,
                patch: str, agent_targets: dict, ident: int, resolved: bool, label: str, has_log: bool) -> dict:
    """calls / kinds / failed are metrics.py's parallel lists: the tool calls, their explore|edit|test|other
    kind, and whether an edit call failed. agent_targets = changed_targets() of the agent's patch."""
    gold = gold_files(tid, gfuncs_by_file, glines)
    exist = {p: g for p, g in gold.items() if g.exists}

    # ---- 2. localization: what was shown (seen), and where the edit attempts aimed (aim), in call order
    seen = 0 if exist else ""
    recent = {}             # gold path -> lines of it in the latest result that showed any
    attempts = []           # (call index, path or None, level, ok); path None = target unreadable (counts as an
    own = set()             # edit for "last successful edit", not for aim). own = the agent's own tests / scripts
    for i, (c, k) in enumerate(zip(calls, kinds)):
        if k == "edit" or (c.tool == "run_command" and k == "test" and not check_kind(c, own)):
            path, lines = edit_target(c, gold, recent)
            if path is not None and (path.startswith("/tmp/") or is_test(path)
                                     or (path not in gold and OWN_NAME.search(path))):
                own.add(path)
            elif k == "edit":
                g = gold.get(path)
                attempts.append((i, path, g.level(lines) if g is not None else 0, not failed[i]))
        if c.peer is None or not exist:
            continue
        args, out = json.dumps(c.args), result_text(c)
        shows = k != "edit"      # an edit's result (diff, error) is seen too, but it isn't where the model looked
        for p, g in exist.items():
            if p in args or p in out:
                strong = True
            elif Path(p).name in args:
                strong = False
            else:
                continue
            lines = g.match(out, strong)
            if lines:
                if shows:
                    recent[p] = lines
                seen = max(seen, g.level(lines))
    aimed = [a for a in attempts if a[1] is not None]
    aim = max((a[2] for a in aimed), default=0)
    aim_paths = {a[1] for a in aimed}

    # ---- 3. edit: the final patch
    src = lambda p: not is_test(p)
    in_gold = lambda p: p in gold
    p_files = [p for p in agent_targets if src(p)]
    hit_files = [p for p in p_files if p in gold]
    gfuncs = {(p, f) for p, fs in gfuncs_by_file.items() if src(p) for f in fs if f != "<module>"}
    pfuncs = {(p, f) for p in hit_files for f in agent_targets[p]}
    p_level = max(ident - 1, 0) if ident >= 2 else 0
    sign = "+" if added(task["patch"], in_gold) else "-"
    g_add = added(task["patch"], in_gold, sign)
    a_add = added(patch, src, sign) if patch.strip() else set()
    gold_sim = round(100 * len(g_add & a_add) / len(g_add)) if g_add else ""

    # ---- 4. validation
    first_try = attempts[0][0] if attempts else None
    last_ok = max((a[0] for a in attempts if a[3]), default=None)
    checks = [(i, check_kind(c, own), c) for i, c in enumerate(calls)]
    checks = [(i, k, c, check_verdict(c)) for i, k, c in checks if k]
    checks = [x for x in checks if x[3]]                       # drop checks that never started
    val_pre = sum(1 for x in checks if first_try is None or x[0] < first_try)
    rp = repro.task_repro(task, calls, checks, first_try)      # was the statement's example exercised?
    val_n = val_kinds = val_last = val_gold = reg_checked = reg_red = ""
    if last_ok is not None:
        after = [(k, c, v) for i, k, c, v in checks if i > last_ok]
        val_n = len(after)
        val_kinds = "+".join(sorted({k for k, _, _ in after}))
        val_last = after[-1][2] if after else ""
        grader_files = [p for p in parse_diff(task["test_patch"]) if base_file(tid, p) is not None]
        if grader_files:
            blob = "\n".join(c.command + "\n" + result_text(c) for _, c, _ in after)
            val_gold = int(any(p in blob for p in grader_files))
        suite = [x for x in (suite_verdict(k, c, v) for k, c, v in after) if x]
        reg_checked = int(bool(suite))
        reg_red = int(bool(suite) and suite[-1] == "red")

    # ---- the first stage that failed
    if resolved:
        stage = "OK"
    elif label == "NO-MODEL":
        stage = "HARNESS"
    elif exist and seen == 0 and aim == 0 and p_level == 0:
        stage = "RETRIEVE"
    elif not attempts and not p_files:
        stage = "NO-EDIT"
    elif aim < 2 and p_level < 2:
        stage = "LOCALIZE"
    elif p_level < 2:
        stage = "APPLY"
    elif not has_log:
        stage = "UNGRADED"
    else:
        stage = "FIX"

    return dict(
        **rp, stage=stage, seen=seen, aim=aim, aim_first=aimed[0][2] if aimed else "", aim_n=len(attempts),
        aim_files=len(aim_paths), aim_gold=len(aim_paths & set(gold)), p_level=p_level, gold_files=len(gold),
        p_gold_files=len(hit_files), p_files=len(p_files), gold_funcs=len(gfuncs), p_gold_funcs=len(gfuncs & pfuncs),
        gold_sim=gold_sim, val_pre=val_pre, val_n=val_n, val_kinds=val_kinds, val_last=val_last, val_gold=val_gold,
        reg_checked=reg_checked, reg_red=reg_red, submitted=int(any(c.tool == "submit_patch" for c in calls)))
