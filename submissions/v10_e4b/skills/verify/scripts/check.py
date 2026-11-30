"""GENERATED from verify.py with ROLE = "coder" (the coder's own check; see ROLE below). Edit verify.py, not this.

Pre-submit checker for the working tree in /workspace, run by the v9 reviewer agent (named submit_patch).

Run through run_skill_script (costs one tool call). Prints the diff, the todo list (/tmp/todo.md) and one
short report ending in "VERIFY RESULT: PASS|FAIL|SKIPPED" and a "NEXT:" line for the reviewer.
It never modifies tracked files, and never writes the todo list.

Todo list (v9): the coder writes /tmp/todo.md in its first command, one numbered requirement of the issue
per line, and appends the reviewer's issues after a failed review. This script prints it as it is, for the
reviewer to check each item against the diff. It is not a gate any more: v8 refused to review without a
fully ticked list, E4B rarely kept one, and 28 of 42 v8 verify runs were refusals.

Checks, in order:
  1. the patch is non-empty;
  2. no test files, harness files (pytest.ini, root conftest.py) or scratch files are changed;
  3. every changed .py file compiles, and every changed package module imports;
  4. no merge/diff markers were pasted into the code;
  5. the closest existing test files still pass. If some fail, the same files are run on a clean
     checkout of HEAD (git worktree in /tmp) and only failures that are NEW are reported.

Tests run the way the grader runs them: PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 python3 -s -m pytest with
--import-mode=prepend. The sandbox's pytest.ini says --import-mode=importlib, but the grader rewrites it
without that option before testing. In importlib mode an installed copy of the package in site-packages
is imported instead of /workspace, so the tests would not exercise the edit at all.

Everything runs under one global deadline (well inside the 240 s script timeout), and a verdict is
always printed. The count of real reviews is kept in /tmp (outside the patch): review 3 is the last one
and tells the reviewer to submit whatever the result; later runs print SKIPPED and say to submit.
"""

import os
import re
import subprocess
import time

START = time.time()
WS = "/workspace"
# ROLE: "reviewer" in verify.py (run by the reviewer: counts reviews, prints the diff and todo list, tells the
# reviewer whether to submit). check.py is this same file with ROLE = "coder" (generated, keep them in sync):
# the coder's own check, run as often as it likes, with no counter, no diff and NEXT lines for the coder.
# v8 traces: 179 of 246 coder pytest commands ran the prompt's example file tests/test_mod.py, which does not
# exist, and 116 imported pkg.mod; a check the coder can call with fixed arguments cannot be copied wrong.
ROLE = "coder"
MAX_RUNS = 3
DEADLINE = 110          # seconds for the whole script
TEST_TIMEOUT = 45       # seconds per pytest run
COUNTER = "/tmp/.swe_verify_runs"
BASE = "/tmp/.swe_verify_base"
TODO = "/tmp/todo.md"
TODO_MAX_LINES = 15
DIFF_MAX_LINES = 150
DIFF_MAX_CHARS = 6000
GENERIC_STEMS = {"__init__", "utils", "util", "models", "base", "main", "compat", "types",
                 "helpers", "common", "core", "exceptions", "constants", "_compat"}
# --import-mode=prepend overrides the sandbox pytest.ini's importlib mode (see the module docstring)
PYTEST_FLAGS = ("-q -rfE --tb=line --import-mode=prepend -p no:cacheprovider -p no:anyio -o timeout=0 "
                "-o norecursedirs='.* build dist venv' -o python_classes='Test* *Test'")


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


def bump_counter():
    n = 0
    try:
        n = int(open(COUNTER).read().strip() or 0)
    except Exception:
        pass
    n += 1
    try:
        open(COUNTER, "w").write(str(n))
    except Exception:
        pass
    return n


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


def run_pytest(tests, cwd, env):
    cmd = "timeout %d python3 -s -m pytest %s %s" % (TEST_TIMEOUT, " ".join(tests), PYTEST_FLAGS)
    return sh(cmd, cwd=cwd, timeout=TEST_TIMEOUT + 10, env=env)


def check_tests(tests):
    """Return (problems, notes)."""
    problems, notes = [], []
    if left() < TEST_TIMEOUT + 10:
        notes.append("skipped existing tests (not enough time left)")
        return problems, notes
    before = untracked()
    env = dict(os.environ, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")   # as the grader
    rc, out, err = run_pytest(tests, WS, env)
    # remove files the tests created, so they do not end up in the patch
    for f in untracked() - before:
        try:
            os.remove(os.path.join(WS, f))
        except OSError:
            pass
    names = " ".join(tests)
    last = ([l for l in out.strip().splitlines() if l.strip()] or ["(no output)"])[-1]
    if rc == 0:
        notes.append("existing tests %s: %s" % (names, last[:120]))
        return problems, notes
    if rc == 5:
        notes.append("no tests collected in %s" % names)
        return problems, notes
    if rc in (-9, 124):
        problems.append("existing tests %s timed out after %ss. Your change may loop forever or be very slow."
                        % (names, TEST_TIMEOUT))
        return problems, notes
    cur = failed_ids(out)

    # Compare with a clean checkout of HEAD, running the SAME files.
    if left() < TEST_TIMEOUT + 15:
        notes.append("existing tests fail (%s) but there was no time to compare with the code before your "
                     "change; check that these failures are unrelated:\n%s" % (last[:100], tail(out, 3)))
        return problems, notes
    sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune" % (BASE, BASE))
    wrc, _, werr = sh("git worktree add --detach %s HEAD -q" % BASE)
    if wrc != 0:
        notes.append("existing tests fail (%s); could not build a clean copy to compare (%s)"
                     % (last[:100], werr.strip()[:80]))
        return problems, notes
    try:
        benv = dict(os.environ, PYTHONPATH=BASE)
        benv.pop("PYTHONSAFEPATH", None)
        brc, bout, _ = run_pytest(tests, BASE, benv)
    finally:
        sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune" % (BASE, BASE))
    base = failed_ids(bout)

    if rc == 1 and cur:
        new = sorted(cur - base) if brc in (0, 1) else []
        old = len(cur & base)
        if brc not in (0, 1):
            notes.append("existing tests fail now and could not run before your change either (ignored)")
        if new:
            errs = []
            for l in out.splitlines():
                l = l.strip()
                if l.startswith("/workspace/") and ": " in l and "Warning" not in l and l not in errs:
                    errs.append(l)
            errs.sort(key=lambda l: is_test_path(l[len("/workspace/"):].split(":")[0]))  # source lines first
            errs = list(reversed(errs[:3]))
            more = "\n    ... and %d more" % (len(new) - 4) if len(new) > 4 else ""
            problems.append("your change breaks %d existing test(s) that passed before:\n%s%s\n  errors:\n%s"
                            % (len(new), "\n".join("    " + short(i) for i in new[:4]), more,
                               tail("\n".join(errs), 4)))
        if old:
            notes.append("%d test(s) already failed before your change (ignored)" % old)
    else:
        # collection error / internal error / failures we could not parse: compare exit codes only
        if brc == 0 or (brc == 1 and rc not in (0, 1)):
            problems.append("existing tests %s fail with your change but not before it (exit %d):\n%s"
                            % (names, rc, tail(out + "\n" + err, 5)))
        else:
            notes.append("existing tests %s also failed before your change (ignored)" % names)
    return problems, notes


def import_check(mod):
    """Import mod the way the grader's tests see it (/workspace first on sys.path, as pytest's prepend
    mode puts it). Returns (rc, stderr, file the module was loaded from)."""
    rc, out, err = sh("PYTHONPATH=%s PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 python3 -s -c "
                      "'import %s as m; print(getattr(m, \"__file__\", \"\") or \"\")'" % (WS, mod), timeout=30)
    lines = out.strip().splitlines()
    return rc, err, (lines[-1].strip() if lines else "")




def print_todo():
    """Print the coder's todo list as it is (read only)."""
    print("=== TODO (%s, written by the coder)" % TODO)
    try:
        lines = [l.rstrip() for l in open(TODO, encoding="utf-8", errors="replace").read().splitlines() if l.strip()]
    except OSError:
        lines = []
    if not lines:
        print("(no todo list: check the diff against the issue's requirements instead)")
    for l in lines[:TODO_MAX_LINES]:
        print(short(l, 200))
    if len(lines) > TODO_MAX_LINES:
        print("... (%d more lines)" % (len(lines) - TODO_MAX_LINES))


def show_diff(changes):
    """The patch the grader would see, capped for the reviewer's context."""
    if not changes:
        return "(empty)"
    rc, diff, _ = sh("git diff HEAD --stat -- . && git diff HEAD -U3 -- . ", timeout=30)
    lines = diff.rstrip().splitlines()
    out, size = [], 0
    for line in lines:
        if len(out) >= DIFF_MAX_LINES or size + len(line) > DIFF_MAX_CHARS:
            out.append("... (diff cut: %d more lines; read_file the changed spots if you need them)"
                       % (len(lines) - len(out)))
            break
        out.append(line[:300])
        size += len(line) + 1
    return "\n".join(out) or "(empty)"


def read_counter():
    try:
        return int(open(COUNTER).read().strip() or 0)
    except Exception:
        return 0


def main():
    if ROLE == "coder":
        run = 0
    elif read_counter() >= MAX_RUNS:
        print("VERIFY RESULT: SKIPPED (the %d reviews are used up)" % MAX_RUNS)
        print("NEXT: call your submit_patch tool now (a function call with no arguments), then answer SUBMITTED.")
        return
    else:
        run = bump_counter()

    problems, notes = [], []
    os.chdir(WS)
    sh("git add -N .")
    rc, out, _ = sh("git diff HEAD --name-status")
    changes = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            changes.append((parts[0][0], parts[-1]))
    if not changes:
        problems.append("the patch is EMPTY: no file under /workspace has been changed.")

    py_files = []
    for status, p in changes:
        name = os.path.basename(p)
        if p in ("pytest.ini", "conftest.py"):
            problems.append("%s is a harness file and must not change. Fix: git checkout HEAD -- %s" % (p, p))
        elif is_test_path(p):
            fix = ("rm %s" % p) if status == "A" else ("git checkout HEAD -- %s" % p)
            problems.append("test file %s was changed; test changes are discarded and not allowed. Fix: %s" % (p, fix))
        elif status == "A" and "/" not in p and p.endswith(".py"):
            problems.append("new top-level file %s looks like a scratch script. Fix: rm %s (unless the issue asks for it)" % (p, p))
        elif re.search(r"\.(orig|rej|bak|swp|log|tmp|db|sqlite3?)$", name) or name.startswith(".adk_exec_"):
            problems.append("stray file %s must be deleted. Fix: rm %s" % (p, p))
        elif status != "D" and p.endswith(".py"):
            py_files.append(p)
        elif status != "D":
            notes.append("non-Python file changed: %s (make sure the issue really needs it)" % p)

    for p in py_files:
        rc, _, err = sh("python3 -m py_compile '%s'" % p, timeout=30)
        if rc != 0:
            problems.append("%s does not compile:\n%s" % (p, tail(err, 4)))

    if py_files:
        rc, diff, _ = sh("git diff HEAD -U0 -- " + " ".join("'%s'" % p for p in py_files))
        for line in diff.splitlines():
            if re.match(r"^\+(<<<<<<<|>>>>>>>|=======\s*$|@@ |\+\+\+ |--- a/)", line):
                problems.append("a diff/merge marker was pasted into the code: %r. Remove it." % line[:100])
                break

    if not any("does not compile" in x for x in problems):
        for m in [m for m in (module_name(p) for p in py_files) if m][:4]:
            if left() < 20:
                notes.append("skipped import check of %s (not enough time left)" % m)
                continue
            rc, err, origin = import_check(m)
            if rc != 0:
                problems.append("import %s fails:\n%s" % (m, tail(err, 4)))
            elif origin and not os.path.realpath(origin).startswith(WS + "/"):
                notes.append("%s is imported from %s, not from /workspace, so tests cannot see the edit "
                             "of it; judge that change by reading the diff" % (m, origin))

    if not problems and py_files:
        tests = find_tests(py_files)
        if tests:
            p2, n2 = check_tests(tests)
            problems += p2
            notes += n2
        else:
            notes.append("no matching existing test file found; run the coder's check or the issue's example")

    print("Changed files: %s" % (", ".join(p for _, p in changes) or "none"))
    if ROLE != "coder":
        print("=== DIFF (what will be graded)")
        print(show_diff(changes))
        print_todo()
        print("===")
    for n in notes:
        print("note: " + n)
    for i, p in enumerate(problems, 1):
        print("PROBLEM %d: %s" % (i, p))
    verdict = "FAIL" if problems else "PASS"
    if ROLE == "coder":
        print("CHECK RESULT: %s" % verdict)
        if verdict == "PASS":
            print("NEXT: if the issue shows example code, run python /tmp/repro.py and check its output. When every "
                  "todo item is done, call submit_patch with request: what you changed in which file and "
                  "function, then check: and one shell command that shows the fix works.")
        else:
            print("NEXT: fix each PROBLEM in the source, then run this check again.")
        return
    print("VERIFY RESULT: %s (review %d of %d)" % (verdict, run, MAX_RUNS))
    if run >= MAX_RUNS:
        print("NEXT: this is the LAST review. Run the coder's check if there is one, then call submit_patch "
              "whatever the result (a function call with no arguments), then answer SUBMITTED with any ISSUE lines.")
    elif verdict == "PASS":
        print("NEXT: run the coder's check or the issue's example, and compare the diff with each todo item and "
              "the issue. If nothing is wrong, call your submit_patch tool (a function call with no arguments), then "
              "answer SUBMITTED. Otherwise answer NOT "
              "SUBMITTED with ISSUE lines.")
    else:
        print("NEXT: do not call submit_patch. Answer NOT SUBMITTED with each PROBLEM as an ISSUE line "
              "(add any problem of your own from comparing the diff with the issue).")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never crash: always give the model a usable answer
        print("VERIFY RESULT: ERROR (verify could not finish: %s: %s)" % (type(exc).__name__, str(exc)[:160]))
        print("NEXT: run `cd /workspace && git diff HEAD | head -150` yourself and compare it with the issue. "
              "If it is right, call submit_patch and answer SUBMITTED; otherwise answer NOT SUBMITTED with ISSUE lines.")
