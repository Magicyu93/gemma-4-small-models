"""The executor's check (v14): an offline replica of the real grading, run on the current /workspace.

Run through run_skill_script (skill `scripts`, file_path scripts/check.py, costs one tool call), no arguments.
Prints the todo list, the repro result and one short report ending in "CHECK RESULT: PASS|FAIL" and a "NEXT:" line.
It never modifies /workspace.

What the grader does (swegemma/harness/verification.py, verify_task), and what this script does:
  1. patch = `git add -N . && git diff HEAD`, minus every section touching a protected file (test_*.py, *_test.py,
     .py under tests/test/testing, conftest.py, pytest.ini, pyproject.toml, setup.cfg, tox.ini, *.pth, ...)
       -> same extraction and rules; a changed protected file is a PROBLEM (the grader throws it away)
  2. fresh container at the base commit, `git apply` the patch
       -> fresh `git worktree` of HEAD in /tmp/.swe_graded, `git apply`; changed files must compile and import
  3. apply the hidden test_patch and run it
       -> the hidden tests are not available (hidden at scoring time too) and v14 writes no test files. Instead the
          planner's /tmp/repro.py runs on the original code (/tmp/.swe_base) and on the patched copy, with
          PYTHONPATH = the copy. Gate only when it reproduces (fails on the original code, not because of a mistake
          in the script): then it must pass with the patch. Otherwise it is reported and ignored.
  4. the grader's pytest command (prepend import mode) on the test files
       -> the same command on the whole existing test suite with the patch, compared with the saved run on the
          original code (SUITE_CACHE, written by the test scout's suite.py): only tests that fail with the patch but
          not without it count
PASS = patch applies, compiles and imports, no protected file changed, no existing test newly broken, and the repro
passes with the patch when it reproduced without it. PASS ends the executor's loop (it replies PASS; the submitter
submits). Todo list: /tmp/todo.md (written by the planner, extended by the executor); each item is marked
[x]/[ ]/[?]/[-] from the diff (see todo_status).

Everything runs under one global deadline (well inside the 240 s script timeout), and a verdict is always printed.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import time

START = time.time()
WS = "/workspace"
DEADLINE = 170          # seconds for the whole script (skill scripts time out at 240 s, or at the task's time left)
TEST_TIMEOUT = 45       # seconds per pytest run
BASE = "/tmp/.swe_base"        # clean copy of HEAD: the code before the change (kept between runs)
GRADED = "/tmp/.swe_graded"    # clean copy of HEAD + the graded patch (rebuilt every run)
PATCH_FILE = "/tmp/.swe_graded.patch"
# v14 writes no test files. The planner's /tmp/repro.py (plain Python, asserts the behaviour the issue asks for) is
# the gate for the fix, but only when it reproduces: it fails on the original code for a reason other than a mistake
# in the script. A repro that passes on the original code, or is broken, is reported and ignored, so it never blocks.
REPRO = "/tmp/repro.py"
REPRO_TIMEOUT = 30
REPRO_BROKEN_TYPES = {"SyntaxError", "IndentationError", "TabError", "NameError", "UnboundLocalError"}
# measurement hook only: test files at their repository paths (/tmp/issue_tests/tests/...), run like the grader's
# hidden tests. The agents are never told about it; scripts/task_validity/probe_check.py puts the real hidden test
# files there to measure how closely this check predicts the grader.
ISSUE_DIR = "/tmp/issue_tests"
TODO = "/tmp/todo.md"
START_FILE = "/tmp/.swe_start"   # written by the test scout's suite.py call, a few seconds after the task starts
CHECK_RAN = "/tmp/.swe_check_ran"   # tells suite.py the executor has started (it stops reverting source edits)
TIME_LIMIT_MIN = 8               # eval_config.yaml max_time_minutes
TIME_STOP_MIN = 6.5              # after this the executor is told to stop so the submitter still runs
TODO_MAX_ITEMS = 12
GENERIC_STEMS = {"__init__", "utils", "util", "models", "base", "main", "compat", "types",
                 "helpers", "common", "core", "exceptions", "constants", "_compat"}
# the grader's flags, plus --import-mode=prepend (the grader rewrites pytest.ini to prepend mode; the sandbox's
# pytest.ini says importlib, which would import the released copy in site-packages instead of the code under test)
PYTEST_FLAGS = ("-q -rfE --tb=line --import-mode=prepend -p no:cacheprovider -p no:anyio -o timeout=0 "
                "-o norecursedirs='.* build dist venv' -o python_classes='Test* *Test'")
PROTECTED_NAMES = {"conftest.py", "pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg", ".pytest.ini",
                   "sitecustomize.py", "usercustomize.py", "_swegemma_stubs.py"}


def time_used():
    """(minutes since the test scout's suite.py call, whether it is past TIME_STOP_MIN); (None, False) if unknown."""
    try:
        used = (time.time() - float(open(START_FILE).read().strip())) / 60.0
    except (OSError, ValueError):
        return None, False
    return used, used >= TIME_STOP_MIN


def load_rtrace():
    """rtrace.py: next to this script (the skill's files), else the copy installed at /tmp/trace.py."""
    import importlib.util
    here = os.path.dirname(os.path.abspath(globals().get("__file__") or "."))
    for path in (os.path.join(here, "rtrace.py"), "/tmp/trace.py"):
        if os.path.isfile(path):
            try:
                spec = importlib.util.spec_from_file_location("rtrace", path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                return mod
            except Exception:
                continue
    return None


def difflines(a, b):
    import difflib
    return [l for l in difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))]


def left():
    return DEADLINE - (time.time() - START)


def sh(cmd, cwd=WS, timeout=60, env=None):
    timeout = max(1, int(min(timeout, left() + 5)))
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return -9, out, "timed out after %ss" % timeout


def tail(text, n=4, width=200):
    lines = [l.rstrip()[:width] for l in text.strip().splitlines() if l.strip()]
    return "\n".join("    " + l for l in lines[-n:])


def short(s, n=90):
    return s if len(s) <= n else s[:n - 3] + "..."


def is_test_path(p):
    name = os.path.basename(p)
    return (p.startswith("tests/") or "/tests/" in p or p.startswith("test/")
            or name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py")


def module_name(p):
    if not p.endswith(".py"):
        return None
    parts = p[:-3].split("/")
    if parts[-1] == "__main__":
        return None                      # importing __main__ runs the program
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts:
        return None
    if len(parts) > 1 and not os.path.exists(os.path.join(WS, parts[0], "__init__.py")):
        return None
    if not all(re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", x) for x in parts):
        return None
    return ".".join(parts)


def find_tests(py_files):
    rc, out, _ = sh("git ls-files -- 'tests/*.py' 'tests/**/*.py'")
    all_tests = [t for t in out.split() if os.path.basename(t).startswith("test_")]
    if not all_tests:
        return []
    picked = []

    def add(t):
        if t in all_tests and t not in picked:
            picked.append(t)

    for p in py_files:
        parts = p[:-3].split("/")
        if parts[0] == "docs_src" and len(parts) >= 3:
            # docs_src/<dir>/<stem>[_py310|_an...].py -> tests/test_tutorial/test_<dir>/test_<stem>.py
            stem = re.sub(r"(_an)?(_py3\d+)?$", "", parts[-1])
            for t in all_tests:
                if t.endswith("/test_%s/test_%s.py" % (parts[-2], stem)):
                    add(t)
            continue
        stem = parts[-1]
        if stem in GENERIC_STEMS or len(stem) < 3:
            stem = parts[-2] if len(parts) > 1 else stem
        stem = stem.lstrip("_")
        if len(stem) < 3:
            continue
        exact = [t for t in all_tests if os.path.basename(t) == "test_%s.py" % stem]
        loose = sorted((t for t in all_tests if stem in os.path.basename(t)[5:] and t not in exact), key=len)
        for t in exact + loose[:1]:
            add(t)
    return picked[:3]


def failed_ids(out):
    """Full node ids from pytest's -rfE short summary ("FAILED <id> - <reason>")."""
    ids = set()
    for line in out.splitlines():
        line = line.rstrip()
        for tag in ("FAILED ", "ERROR "):
            if line.startswith(tag):
                ids.add(line[len(tag):].split(" - ", 1)[0].strip())
    return ids


def untracked():
    rc, out, _ = sh("git ls-files --others --exclude-standard -z")
    return set(x for x in out.split("\0") if x)


def read_todo():
    """Items of /tmp/todo.md: numbered lines, or every non-empty line when none is numbered."""
    try:
        lines = [l.strip() for l in open(TODO, encoding="utf-8", errors="replace").read().splitlines() if l.strip()]
    except OSError:
        return []
    lines = [l for l in lines if l not in ("EOF", "PLAN", "```")]
    numbered = [l for l in lines if re.match(r"^\d+[.)]\s", l)]
    return numbered or lines


def changed_view(py_files):
    """(added + removed text, enclosing def/class names) of the changed lines. Removed lines count too: plan items
    often name what is replaced ("`OLD_NAME`: replace with ...")."""
    rc, diff, _ = sh("git diff HEAD -U0 -- . ", timeout=30)
    added = "\n".join(l[1:] for l in diff.splitlines()
                      if l[:1] in "+-" and not l.startswith("+++") and not l.startswith("---"))
    names = set()
    cur, spans = None, {}
    for l in diff.splitlines():
        if l.startswith("+++ "):
            cur = l[6:] if l.startswith("+++ b/") else None
        m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", l)
        if m and cur in py_files:
            first, n = int(m.group(1)), int(m.group(2) or 1)
            spans.setdefault(cur, []).append((first, max(n, 1)))
    defre = re.compile(r"^(\s*)(?:async\s+def|def|class)\s+(\w+)")
    for f, hunks in spans.items():
        try:
            src = open(os.path.join(WS, f), encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            continue
        for first, n in hunks:
            for ln in range(first, min(first + n, first + 50)):
                if not 1 <= ln <= len(src):
                    continue
                m = defre.match(src[ln - 1])
                if m:
                    names.add(m.group(2))
                indent = len(src[ln - 1]) - len(src[ln - 1].lstrip()) if src[ln - 1].strip() else 10 ** 6
                for k in range(ln - 2, -1, -1):          # enclosing defs/classes, innermost first
                    m = defre.match(src[k])
                    if m and len(m.group(1)) < indent:
                        names.add(m.group(2))
                        indent = len(m.group(1))
                        if indent == 0:
                            break
    return added, names


def todo_status(items, changed, py_files):
    """[(mark, item, missing anchors)] for the todo items, computed from the diff."""
    if not items:
        return []
    added, names = changed_view(py_files)
    paths = [p for _, p in changed]

    def as_path(a):
        """The repo-relative path an anchor names, or None when it is a code name."""
        f = a[len("/workspace/"):] if a.startswith("/workspace/") else a
        f = f[2:] if f.startswith("./") else f
        if " " in f or not re.search(r"\.[A-Za-z0-9]{1,5}$", f):
            return None
        if "/" in f or f.endswith(".py") or os.path.exists(os.path.join(WS, f)) or any(p.endswith(f) for p in paths):
            return f
        return None

    out = []
    for item in items:
        anchors = [a.strip() for a in re.findall(r"`([^`]+)`", item) if a.strip()]
        if not anchors:
            out.append(("?", item, []))
            continue
        files = [f for f in (as_path(a) for a in anchors) if f]
        if any(is_test_path(f) or f.startswith("docs/") or f.endswith((".md", ".rst")) for f in files):
            out.append(("-", item, []))      # tests/docs: changes there are discarded or not allowed
            continue
        missing = []
        for a in anchors:
            f = as_path(a)
            if f:
                ok = any(p == f or p.endswith("/" + f) for p in paths)
            else:
                name = re.sub(r"\(.*\)$", "", a).strip()   # `foo()` / `foo(x=1)` -> foo
                last = name.split(".")[-1]
                ok = bool(name) and (name in added or last in names or (last and last in added))
            if not ok:
                missing.append(a)
        out.append(("x" if not missing else " ", item, missing))
    return out


def print_todo(status, have_file):
    if not have_file:
        print("=== TODO: no todo list in %s" % TODO)
        return
    done = sum(m == "x" for m, _, _ in status)
    print("=== TODO (%s): %d of %d done" % (TODO, done, len(status)))
    for mark, item, missing in status[:TODO_MAX_ITEMS]:
        line = "[%s] %s" % (mark, short(item, 200))
        if mark == "?":
            line += "   (no backticked names: check it yourself)"
        if mark == "-":
            line += "   (a test or docs file: do not change it, skip this item)"
        if missing:
            line += "   (not yet in your changes: %s)" % ", ".join(missing[:4])
        print(line)
    if len(status) > TODO_MAX_ITEMS:
        print("... (%d more items)" % (len(status) - TODO_MAX_ITEMS))


def is_protected(p):
    """swegemma verification._is_protected_test_or_config_path: the grader drops these from the patch."""
    parts = p.split("/")
    name = parts[-1]
    if name in PROTECTED_NAMES or name.endswith(".pth"):
        return True
    if (name.startswith("test_") and name.endswith(".py")) or name.endswith("_test.py"):
        return True
    return bool({"tests", "test", "testing"} & {x.lower() for x in parts[:-1]}) and name.endswith(".py")


def graded_patch():
    """(patch the grader would apply, its files, protected files dropped from it)."""
    sh("git add -N .")
    rc, full, _ = sh("git diff HEAD --binary", timeout=30)
    kept, files, dropped = [], [], []
    for sec in re.split(r"(?m)^(?=diff --git )", full):
        if not sec.strip():
            continue
        m = re.match(r'diff --git "?a/(.+?)"? "?b/(.+?)"?\n', sec)
        paths = [m.group(1), m.group(2)] if m else []
        if any(is_protected(p) for p in paths):
            dropped.append(paths[-1])
        else:
            kept.append(sec)
            files.append(paths[-1] if paths else "?")
    return "".join(kept), files, dropped


def fresh_copy(path, keep=False):
    """A clean git worktree of HEAD at path. keep: reuse it if it is already there (HEAD never changes)."""
    if keep and os.path.isfile(os.path.join(path, ".git")):
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=path)
        return None
    sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune" % (path, path))
    rc, _, err = sh("git worktree add --detach %s HEAD -q" % path)
    return None if rc == 0 else (err.strip()[:200] or "git worktree add failed")


def pytest_in(copy, tests):
    """Run pytest on test files inside a copy, the way the grader runs the hidden tests."""
    env = dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")
    cmd = "timeout %d python3 -s -m pytest %s %s" % (TEST_TIMEOUT, " ".join(tests), PYTEST_FLAGS)
    return sh(cmd, cwd=copy, timeout=TEST_TIMEOUT + 10, env=env)


def summary_line(out):
    lines = [l for l in out.strip().splitlines() if l.strip()]
    return lines[-1][:160] if lines else "(no output)"


def failure_lines(out, err="", n=5):
    """The FAILED/ERROR summary lines and the tb=line error lines, most useful first."""
    keep = []
    for l in (out + "\n" + err).splitlines():
        s = l.strip()
        if s.startswith(("FAILED ", "ERROR ")) or re.match(r"^/.*:\d+: \w*(Error|Exception)", s) or \
                re.match(r"^E\s+", s) or "Error:" in s and not s.startswith(("=", "_")):
            if s not in keep:
                keep.append(s)
    return tail("\n".join(keep[:n * 2]), n, 240) if keep else tail(out + "\n" + err, n, 240)


def issue_files():
    """Repository-relative paths of the files under ISSUE_DIR."""
    out = []
    for root, _, fs in os.walk(ISSUE_DIR):
        for f in fs:
            out.append(os.path.relpath(os.path.join(root, f), ISSUE_DIR))
    return sorted(out)


def run_repro(copy):
    """(exit code, stdout + stderr) of /tmp/repro.py run against the code in copy (same as the repro skill)."""
    env = dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    rc, out, err = sh("timeout %d python3 -s %s" % (REPRO_TIMEOUT, REPRO), cwd=copy, timeout=REPRO_TIMEOUT + 10, env=env)
    sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=copy, timeout=20) if copy == BASE else None
    return rc, (out + "\n" + err).strip()


def repro_error_line(text):
    for line in reversed(text.splitlines()):
        s = line.strip()
        if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Warning|Interrupt)\b(:|$)", s) or s.startswith("AssertionError"):
            return s[:240]
    return ""


def repro_verdict(rc, text):
    """passes | timeout | broken | fails (kept in step with the planner's repro skill)."""
    if rc == 0:
        return "passes"
    if rc in (124, -9):
        return "timeout"
    etype = repro_error_line(text).split(":", 1)[0].split(".")[-1]
    return "broken" if etype in REPRO_BROKEN_TYPES else "fails"


def run_issue_test(copy):
    """(exit code, output) of the hidden test files under ISSUE_DIR (measurement only), placed in copy."""
    placed, targets = [], []
    for rel in issue_files():
        full = os.path.join(copy, rel)
        os.makedirs(os.path.dirname(full) or copy, exist_ok=True)
        shutil.copyfile(os.path.join(ISSUE_DIR, rel), full)
        placed.append(rel)
        name = os.path.basename(rel)
        if name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py")):
            targets.append(rel)
    try:
        rc, out, err = pytest_in(copy, targets)
    finally:
        for rel in placed:      # put the copy back as it was (tracked files to HEAD, new files removed)
            if sh("git ls-files --error-unmatch '%s'" % rel, cwd=copy, timeout=10)[0] == 0:
                sh("git checkout -q HEAD -- '%s'" % rel, cwd=copy, timeout=10)
            else:
                try:
                    os.remove(os.path.join(copy, rel))
                except OSError:
                    pass
    return rc, out, err


def passed_ok(rc, out):
    """The grader's rule: exit 0 and at least one passed test."""
    return rc == 0 and re.search(r"\b[1-9]\d* passed", out) is not None and "no tests ran" not in out


def check_existing(tests, have_base):
    """Existing related test files, run whole in the graded copy; only failures that are new against the base
    copy count. Returns (problems, notes)."""
    problems, notes = [], []
    if left() < TEST_TIMEOUT + 10:
        return problems, ["skipped existing tests (not enough time left)"]
    names = " ".join(tests)
    rc, out, err = pytest_in(GRADED, tests)
    if rc == 0:
        return problems, ["existing tests %s: %s" % (names, summary_line(out))]
    if rc == 5:
        return problems, ["no tests collected in %s" % names]
    if rc in (-9, 124):
        return ["existing tests %s timed out after %ss: your change may loop forever or be very slow."
                % (names, TEST_TIMEOUT)], notes
    if not have_base or left() < TEST_TIMEOUT + 10:
        notes.append("existing tests fail (%s); no time to compare with the code before your change:\n%s"
                     % (summary_line(out)[:100], failure_lines(out, err, 3)))
        return problems, notes
    brc, bout, _ = pytest_in(BASE, tests)
    cur, base = failed_ids(out), failed_ids(bout)
    if rc == 1 and cur and brc in (0, 1):
        new = sorted(cur - base)
        if new:
            more = "\n    ... and %d more" % (len(new) - 4) if len(new) > 4 else ""
            problems.append("your patch breaks %d existing test(s) that pass without it (the grader runs these "
                            "files whole):\n%s%s\n  errors:\n%s"
                            % (len(new), "\n".join("    " + short(i, 150) for i in new[:4]), more,
                               failure_lines(out, err, 4)))
        if cur & base:
            notes.append("%d existing test(s) already fail without your change (ignored)" % len(cur & base))
    elif brc == 0 or (brc == 1 and rc not in (0, 1)):
        problems.append("existing tests %s fail with your patch but not without it (exit %d):\n%s"
                        % (names, rc, failure_lines(out, err, 5)))
    else:
        notes.append("existing tests %s also fail without your change (ignored)" % names)
    return problems, notes


# ---- full test suite gate (2026-11-19) ----------------------------------------------------------------------------
# The whole tests/ folder runs on the code with the change; only tests that FAIL NOW but did not fail on the code
# before the change count. Measured on fastapi_9753 in the real env image: the whole suite (2,700 tests) takes
# ~11 s; rich ~4 s. 10 fastapi tests already fail before any change (environment), so the comparison with the
# code before the change is what makes the result usable. The run on the code before the change happens once per
# task and is cached in SUITE_CACHE (HEAD never changes). A new failure is re-run alone once and counts only if it
# fails again (flaky tests). When the suite is too slow (SUITE_TIMEOUT) the closest test files are run instead.
SUITE_TIMEOUT = 75          # seconds for one run of the whole suite
SUITE_CACHE = "/tmp/.swe_suite_base.json"
SUITE_RERUN_MAX = 30        # new failures re-run alone to rule out flaky tests
SUITE_SHOW = 4              # new failures printed (the context is small)
SUITE_EXTRA = " --continue-on-collection-errors -p no:randomly"


def suite_env(copy):
    return dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")


def suite_roots(copy):
    for d in ("tests", "test", "testing"):
        if os.path.isdir(os.path.join(copy, d)):
            return [d]
    return []


def run_suite(copy, targets, timeout):
    cmd = "timeout %d python3 -s -m pytest %s %s%s" % (timeout, " ".join(targets), PYTEST_FLAGS, SUITE_EXTRA)
    t0 = time.time()
    rc, out, err = sh(cmd, cwd=copy, timeout=timeout + 10, env=suite_env(copy))
    return rc, out, err, time.time() - t0


def suite_last(out):
    lines = [l for l in out.strip().splitlines() if l.strip()]
    return lines[-1][:160] if lines else "(no output)"


def suite_counts(out):
    counts = {}
    for n, k in re.findall(r"(\d+) (passed|failed|errors?)\b", suite_last(out)):
        counts["error" if k.startswith("error") else k] = int(n)
    return counts


def suite_reasons(out):
    """{node id: short reason} from pytest's -rfE summary ("FAILED <id> - <reason>")."""
    reasons = {}
    for line in out.splitlines():
        for tag in ("FAILED ", "ERROR "):
            if line.startswith(tag):
                nid, _, why = line[len(tag):].partition(" - ")
                reasons[nid.strip()] = why.strip()
    return reasons


def suite_where(out, n=3):
    """--tb=line error lines (path:line: error), source files before test files."""
    errs = []
    for l in out.splitlines():
        s = l.strip()
        if re.match(r"^/\S+\.py:\d+: ", s) and "Warning" not in s and s not in errs:
            errs.append(s)
    rel = lambda s: re.sub(r"^/(workspace|tmp/[^/]+)/", "", s.split(":")[0])
    errs.sort(key=lambda s: is_test_path(rel(s)))
    return errs[:n]


def assert_only(lines):
    """True when every failure line is an assert inside a test file and none points at the source: old tests of a
    behaviour the patch changed (M1 replay 2026-11-22: 14 of 30 false FAILs on correct gold patches looked like
    this; source errors (TypeError, NameError ... in the package) stay a PROBLEM)."""
    if not lines:
        return False
    for s in lines:
        path, _, rest = s.partition(".py:")
        rel = re.sub(r"^/(workspace|tmp/[^/]+)/", "", path + ".py")
        msg = rest.partition(": ")[2]
        if not is_test_path(rel) or not re.match(r"(assert\b|AssertionError)", msg):
            return False
    return True


def suite_baseline(roots, make_base, drop_base):
    """Result of the whole suite on the code before the change (cached per task), or None when there is no time."""
    key = sh("git rev-parse HEAD", cwd=WS, timeout=10)[1].strip() + ":" + " ".join(roots)
    try:
        cached = json.load(open(SUITE_CACHE))
        if cached.get("key") == key:
            return cached
    except (OSError, ValueError):
        pass
    budget = int(min(SUITE_TIMEOUT, left() - 25))
    if budget < 20:
        return None
    base = make_base()
    if not base:
        return {"status": "no clean copy of the code before the change"}
    try:
        rc, out, err, secs = run_suite(base, roots, budget)
    finally:
        drop_base()
    res = {"key": key, "secs": round(secs, 1), "rc": rc}
    if rc in (-9, 124):
        if budget < SUITE_TIMEOUT:
            return None                      # cut short by this run's deadline: try again next time
        res["status"] = "slower than %ds" % SUITE_TIMEOUT
    elif rc in (0, 1):
        res["status"] = "ok"
        res["failed"] = sorted(failed_ids(out))
    else:
        res["status"] = "pytest exit %d" % rc
    try:
        json.dump(res, open(SUITE_CACHE, "w"))
    except OSError:
        pass
    return res


def suite_gate(cur, make_base, drop_base=lambda: None, cleanup=lambda: None):
    """Run the whole suite in cur (the code with the change) and compare with the code before the change.
    make_base() returns the path of a clean copy of HEAD (or None); drop_base() releases it; cleanup() removes
    files the tests created in cur. Returns (ran, problems, notes); ran=False: fall back to the closest test files."""
    roots = suite_roots(cur)
    if not roots:
        return False, [], ["no tests/ folder: the full test suite was not run"]
    bl = suite_baseline(roots, make_base, drop_base)
    if bl is None:
        return False, [], ["full test suite not run (not enough time left)"]
    if bl["status"] != "ok":
        return False, [], ["full test suite not used (%s)" % bl["status"]]
    if left() < bl["secs"] * 1.5 + 15:
        return False, [], ["full test suite not run (not enough time left)"]
    budget = int(max(20, min(SUITE_TIMEOUT, left() - 10, bl["secs"] * 3 + 20)))
    rc, out, err, secs = run_suite(cur, roots, budget)
    cleanup()
    if rc in (-9, 124):
        return True, ["the full test suite timed out after %ds with your change (it takes %.0fs without it): your "
                      "change may loop forever or be very slow." % (budget, bl["secs"])], []
    if rc not in (0, 1):
        return True, ["the test suite cannot run with your change (pytest exit %d; it runs without it):\n%s"
                      % (rc, "\n".join("    " + l[:200] for l in (out + "\n" + err).strip().splitlines()[-4:]))], []
    before = set(bl["failed"])
    new = sorted(failed_ids(out) - before)
    reasons = suite_reasons(out)
    where = suite_where(out)
    flaky, wout = [], out
    if new and left() > 15:
        ids = new[:SUITE_RERUN_MAX]
        rc2, out2, _, _ = run_suite(cur, [shlex.quote(i) for i in ids], int(min(SUITE_TIMEOUT, max(10, left() - 5))))
        cleanup()
        if rc2 in (0, 1, 5):
            again = failed_ids(out2)
            flaky = [i for i in ids if i not in again]
            new = [i for i in ids if i in again] + new[SUITE_RERUN_MAX:]
            where = suite_where(out2) or where
            wout = out2
    n = suite_counts(out)
    head = "FULL TEST SUITE (%d passed, %d failed, %.0fs): " % (
        n.get("passed", 0), n.get("failed", 0) + n.get("error", 0), secs)
    notes = []
    if before:
        notes.append("%d test(s) already fail without your change (ignored)" % len(before))
    if flaky:
        notes.append("%d test(s) failed once but passed when run again (flaky, ignored)" % len(flaky))
    if not new:
        notes.insert(0, head + "no test that passes without your change fails with it")
        return True, [], notes
    notes.insert(0, head + "%d test(s) that pass without your change fail with it" % len(new))
    shown = "\n".join("    " + i[:140] + (" - " + reasons[i][:110] if reasons.get(i) else "") for i in new[:SUITE_SHOW])
    more = "\n    ... and %d more" % (len(new) - SUITE_SHOW) if len(new) > SUITE_SHOW else ""
    at = ("\n  where:\n" + "\n".join("    " + e[:200] for e in where)) if where else ""
    if new and assert_only(suite_where(wout, n=999)):
        notes.append("WARNING (not a PROBLEM: each one fails on an assert in the test file, as old tests do when the "
                     "issue changes that behaviour): your change breaks %d existing test(s) that pass without it:\n%s%s%s"
                     "\n  Expected if the issue asks for exactly this change; otherwise fix the source."
                     % (len(new), shown, more, at))
        return True, [], notes
    return True, ["your change breaks %d existing test(s) that pass without it:\n%s%s%s\n  If the issue asks for "
                  "exactly this change of behaviour, these old tests are expected to fail (the real fix updates them; "
                  "your changes to tests are discarded), so leave them. Otherwise fix the source."
                  % (len(new), shown, more, at)], notes
# ---- end of full test suite gate ----------------------------------------------------------------------------------


def import_check(mod, copy):
    """Import mod from copy, as the grader's tests see it. Returns (rc, stderr, file it was loaded from)."""
    rc, out, err = sh("PYTHONPATH=%s PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 python3 -s -c "
                      "'import %s as m; print(getattr(m, \"__file__\", \"\") or \"\")'" % (copy, mod),
                      cwd=copy, timeout=30)
    lines = out.strip().splitlines()
    return rc, err, (lines[-1].strip() if lines else "")


def main():
    global DEADLINE
    problems, notes = [], []
    os.chdir(WS)
    used, _ = time_used()        # skill scripts are killed at the task's time left: finish well before that
    if used is not None:
        DEADLINE = max(15, min(DEADLINE, TIME_LIMIT_MIN * 60 - used * 60 - 25))
    try:
        open(CHECK_RAN, "w").write(str(time.time()))
    except OSError:
        pass
    patch, files, dropped = graded_patch()
    rc, out, _ = sh("git diff HEAD --name-status")
    changes = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            changes.append((parts[0][0], parts[-1]))
    status_of = {p: s for s, p in changes}

    # 1. what the grader keeps
    for p in dropped:
        fix = ("rm %s" % p) if status_of.get(p) == "A" else ("git checkout HEAD -- %s" % p)
        problems.append("%s is a test or config file: the grader throws this change away and grades your patch "
                        "without it. Undo it (%s) and make the fix work in the source code alone." % (p, fix))
    py_files = []
    for p in files:
        name = os.path.basename(p)
        status = status_of.get(p, "M")
        if status == "A" and "/" not in p and p.endswith(".py"):
            problems.append("new top-level file %s looks like a scratch script and would be part of the graded "
                            "patch. Fix: rm %s (unless the issue asks for it)" % (p, p))
        elif re.search(r"\.(orig|rej|bak|swp|log|tmp|db|sqlite3?)$", name) or name.startswith(".adk_exec_"):
            problems.append("stray file %s would be part of the graded patch. Fix: rm %s" % (p, p))
        elif status != "D" and p.endswith(".py"):
            py_files.append(p)
    no_change = not patch.strip()

    # 2. fresh copies: the code before the change, and the code the grader would test
    have_base = fresh_copy(BASE, keep=True) is None
    built = None
    if not no_change:
        err = fresh_copy(GRADED)
        if err:
            notes.append("could not build a clean copy to test in (%s)" % err)
        else:
            open(PATCH_FILE, "w").write(patch)
            rc, out, err2 = sh("git apply --whitespace=nowarn %s" % PATCH_FILE, cwd=GRADED)
            if rc != 0:
                problems.append("the graded patch does not apply to a clean checkout:\n%s" % tail(err2 or out, 3))
            else:
                built = GRADED

    if built:
        for p in py_files:
            rc, _, err = sh("python3 -m py_compile '%s'" % p, cwd=built, timeout=30)
            if rc != 0:
                problems.append("%s does not compile:\n%s" % (p, tail(err, 4)))
        rc, diff, _ = sh("git diff HEAD -U0 -- " + " ".join("'%s'" % p for p in py_files)) if py_files else (0, "", "")
        for line in diff.splitlines():
            if re.match(r"^\+(<<<<<<<|>>>>>>>|=======\s*$|@@ |\+\+\+ |--- a/)", line):
                problems.append("a diff/merge marker was pasted into the code: %r. Remove it." % line[:100])
                break
        if not any("does not compile" in x for x in problems):
            for m in [m for m in (module_name(p) for p in py_files) if m][:4]:
                if left() < 30:
                    notes.append("skipped import check of %s (not enough time left)" % m)
                    continue
                rc, err, origin = import_check(m, built)
                if rc != 0:
                    problems.append("import %s fails:\n%s" % (m, tail(err, 4)))

    # 3. the planner's repro, run with call tracing (rtrace.py, the same code as the planner's /tmp/trace.py).
    #    A gate only when it is trusted: it fails on the original code as an issue (not a mistake in the script, not a
    #    missing dependency) and runs the code the todo list changes. Its printed output before and after the patch is
    #    always shown, so the executor sees what the patch changed.
    rp_lines, repro_fixed = [], False
    rt = load_rtrace()
    if not os.path.isfile(REPRO):
        rp_lines.append("no %s: only the existing test suite checks your patch" % REPRO)
    elif rt is None:
        rp_lines.append("repro runner missing: not used")
    elif sh("python3 -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], \"exec\")' %s" % REPRO,
            timeout=20)[0] != 0:
        rp_lines.append("%s does not compile: not used" % REPRO)
    elif have_base and left() > 25:
        try:
            rb = rt.run(BASE)
        finally:
            sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE, timeout=20)
        vb = rt.classify(rb)
        targets = rt.read_targets(TODO)
        rows = rt.reach(rb, targets, copy=BASE)
        ok_reach = rt.reached(rows) or (not targets and bool(rb["calls"]))
        only_new = bool(rows) and all(r[2].startswith("NEW") for r in rows)
        mocks = getattr(rt, "mock_lines", lambda: [])()
        trusted = vb == "reproduced" and (ok_reach or only_new) and not mocks
        beline = rt.error_line(rb["out"]) or ("exit %d" % rb["rc"])
        why = {"passes": "it passes, so it does not show the issue",
               "timeout": "it times out", "broken": "it does not run (%s)" % beline,
               "self-error": "the error is a mistake in the script itself (%s)" % beline,
               "missing-name": "it only fails on an import (%s)" % beline,
               "env-error": "a missing dependency (%s)" % beline,
               "reproduced": ("it mocks or patches code (%s)" % mocks[0][:80]) if mocks else
                             "it never runs the code your todo list changes"}[vb]
        if trusted:
            rp_lines.append("without your change: FAILS, as it should (reproduces the issue and runs the todo code): %s" % beline)
        else:
            rp_lines.append("without your change: not used as a gate: %s" % why)
        if built and left() > 20:
            rg = rt.run(built)
            ob, og = rt.normalize(rb["stdout"], BASE), rt.normalize(rg["stdout"], built)
            same = ob == og and rb["rc"] == rg["rc"] and rt.exc_signature(rb) == rt.exc_signature(rg)
            geline = rt.error_line(rg["out"]) or ("exit %d" % rg["rc"])
            if trusted and rg["rc"] == 0:
                rp_lines.append("with your patch: PASSES")
                repro_fixed = True
            elif trusted:
                rp_lines.append("with your patch: FAILS: %s\n%s" % (geline, tail(rg["out"], 4, 220)))
                problems.append("the repro still fails with your patch (see REPRO above), so the issue is not fixed "
                                "yet.%s Fix the source code; change %s only where it contradicts the issue text, never "
                                "by weakening an assert." % (
                                    " Your patch changes nothing the repro prints or raises: either it does not reach the cause, or the "
                                    "repro checks something else than the issue."
                                    if same else "", REPRO))
            else:
                rp_lines.append("with your patch: %s" % ("same result and output as without it" if same else
                                ("exit 0" if rg["rc"] == 0 else "fails: " + geline) + ", output changed"))
            if not same:
                diff = [l for l in difflines(ob, og)][:6]
                if diff:
                    rp_lines.append("output change (- without your change, + with it):\n" + "\n".join("    " + l[:200] for l in diff))
        elif not no_change:
            rp_lines.append("with your patch: not run (no clean copy or no time left)")
    if issue_files() and have_base and built and left() > 20:     # measurement hook (probe_check.py), never seen by agents
        hrc, hout, herr = run_issue_test(built)
        rp_lines.append("hidden tests (probe) with your patch: %s" % ("PASS" if passed_ok(hrc, hout) else "FAIL"))
        if not passed_ok(hrc, hout):
            problems.append("hidden tests (probe) fail:\n%s" % failure_lines(hout, herr, 4))

    # 4. existing tests: the whole test suite, compared with the code before the change (fallback, when the suite
    #    is too slow or there is no time: the closest test files, run whole like the grader runs the hidden files)
    broken = any("does not compile" in x or x.startswith("import ") or "does not apply" in x for x in problems)
    if built and py_files and not broken:
        ran, p2, n2 = suite_gate(GRADED, lambda: BASE if have_base else None)
        if repro_fixed:      # the issue is shown fixed: old tests of the old behaviour may break (the real fix updates them)
            warn = [x for x in p2 if x.startswith("your change breaks")]
            p2 = [x for x in p2 if not x.startswith("your change breaks")]
            notes += ["WARNING (not a PROBLEM, because the repro passes with your patch): " + w.split("\n  If the issue")[0]
                      + "\n  Expected if the issue changes exactly this behaviour; otherwise fix the source." for w in warn]
        problems += p2
        notes += n2
        if not ran and not problems:
            tests = find_tests(py_files)
            if tests:
                p2, n2 = check_existing(tests, have_base)
                problems += p2
                notes += n2
            else:
                notes.append("no matching existing test file found")

    # report
    items = read_todo()
    status = todo_status(items, changes, py_files) if changes else [(" ", i, []) for i in items]
    open_items = [item for mark, item, _ in status if mark == " "]   # [?]/[-] items are never named in NEXT
    first_open = (re.match(r"^(\d+)[.)]", open_items[0]) or [None, None])[1] if open_items else None

    print_todo(status, bool(items))
    print("=== REPRO (%s: run on the original code and on your patch)" % REPRO)
    for l in rp_lines:
        print(l)
    print("=== CHECK (the graded patch, applied to a clean checkout)")
    print("Graded files: %s" % (", ".join(files) or "none"))
    for n in notes:
        print("note: " + n)
    if no_change:
        print("CHECK RESULT: FAIL (EMPTY PATCH: no source file in /workspace is changed%s)"
              % ("; changes to test and config files do not count" if dropped else ""))
        print("NEXT: the code is exactly as it was before: nothing has been edited. Code written in a reply (a ```json "
              "or ```python block, a diff, a list of edits) is never applied; only an edit_file call changes a file. "
              "Call edit_file now with your change, then run this check again; never stop with an empty patch, it "
              "scores 0.")
        return
    for i, p in enumerate(problems, 1):
        print("PROBLEM %d: %s" % (i, p))
    used, time_up = time_used()
    if used is not None:
        print("TIME: about %.1f of %d minutes used" % (used, TIME_LIMIT_MIN))
    verdict = "FAIL" if problems else "PASS"
    print("CHECK RESULT: %s" % (verdict if problems else (
        "PASS (verified: the repro reproduced the issue and passes with your patch)" if repro_fixed else
        "PASS (not verified by the repro: the patch applies, compiles and imports; old tests that break do so only on "
        "an assert, see WARNING)" if any(n.startswith("WARNING") for n in notes) else
        "PASS (not verified by the repro: the patch applies, compiles, imports and breaks no existing test)")))
    todo_next = ""
    if open_items:
        todo_next = ("todo item %s is open: %s." % (first_open or "1", short(re.sub(r"^\d+[.)]\s*", "", open_items[0]), 120)))
    if verdict == "FAIL":
        if time_up:
            print("NEXT: time is up (%.1f of %d minutes used): reply with the word STOP now, so the patch is "
                  "submitted as it is." % (used, TIME_LIMIT_MIN))
        else:
            print("NEXT: do not stop: fix each PROBLEM in the source code, then run this check again." + (" Also " + todo_next if todo_next else ""))
    else:
        if time_up or not todo_next:
            print("NEXT: the work is done: reply with the word PASS and one line on what you changed, and no tool call.")
        else:
            print("NEXT: " + todo_next + " If it is needed, do it and check again; otherwise reply with the word PASS "
                  "and one line on what you changed, and no tool call.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never crash: always give the model a usable answer
        print("CHECK RESULT: ERROR (the check could not finish: %s: %s)" % (type(exc).__name__, str(exc)[:160]))
        print("NEXT: run this check again once; if it fails the same way, run "
              "`cd /workspace && git diff HEAD | head -80` and compare it with the issue.")
