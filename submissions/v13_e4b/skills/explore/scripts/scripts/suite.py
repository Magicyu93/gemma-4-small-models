"""The explorer's test runner (v13): the whole existing test suite on the unchanged code, and the behaviour test.

Run through run_skill_script (costs one tool call), no arguments. It never modifies /workspace.
  1. The whole tests/ folder on a clean copy of HEAD (/tmp/.swe_base, the same copy check.py uses), with the grader's
     pytest command and flags (prepend import mode, PYTHONPATH = the copy). The result is saved in
     /tmp/.swe_suite_base.json in check.py's format, so check.py never runs the suite on the unchanged code again and
     only pays for the run with the change. Later calls reuse the saved result (HEAD never changes).
  2. When the behaviour test exists (tests/test_swe_issue.py or /tmp/test_issue.py, the newer one), it is copied to
     tests/test_swe_issue.py inside the clean copy and run the way the grader runs the hidden tests. It should FAIL:
     the hidden tests fail before the real fix.
The hidden tests are not in the repository, so the existing suite normally has no failure caused by the issue; the
tests that already fail are environment failures, and check.py ignores them.

The first call also records the start time in /tmp/.swe_start; check.py prints the time used since then.
Self-contained on purpose (skill scripts run as a single file); keep the helpers in step with check.py.
"""

import json
import os
import re
import shutil
import subprocess
import time

START = time.time()
WS = "/workspace"
DEADLINE = 200                 # seconds for the whole script (skill scripts time out at 240 s)
SUITE_TIMEOUT = 75             # same as check.py: slower suites are not used as a gate
TEST_TIMEOUT = 45
BASE = "/tmp/.swe_base"
SUITE_CACHE = "/tmp/.swe_suite_base.json"
START_FILE = "/tmp/.swe_start"
CHECK_RAN = "/tmp/.swe_check_ran"   # written by check.py: the executor has started
ISSUE_TEST = "/tmp/test_issue.py"
ISSUE_TEST_WS = "tests/test_swe_issue.py"
SHOW_FAILED = 5
PYTEST_FLAGS = ("-q -rfE --tb=line --import-mode=prepend -p no:cacheprovider -p no:anyio -o timeout=0 "
                "-o norecursedirs='.* build dist venv' -o python_classes='Test* *Test'")
SUITE_EXTRA = " --continue-on-collection-errors -p no:randomly"


def left():
    return DEADLINE - (time.time() - START)


def sh(cmd, cwd=WS, timeout=60, env=None):
    timeout = max(1, int(min(timeout, left() + 5)))
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return -9, out, "timed out after %ss" % timeout


def tail(text, n=4, width=240):
    lines = [l.rstrip()[:width] for l in text.strip().splitlines() if l.strip()]
    return "\n".join("    " + l for l in lines[-n:])


def last_line(out):
    lines = [l for l in out.strip().splitlines() if l.strip()]
    return lines[-1][:160] if lines else "(no output)"


def failed_ids(out):
    ids = set()
    for line in out.splitlines():
        line = line.rstrip()
        for tag in ("FAILED ", "ERROR "):
            if line.startswith(tag):
                ids.add(line[len(tag):].split(" - ", 1)[0].strip())
    return ids


def reasons(out):
    res = {}
    for line in out.splitlines():
        for tag in ("FAILED ", "ERROR "):
            if line.startswith(tag):
                nid, _, why = line[len(tag):].partition(" - ")
                res[nid.strip()] = why.strip()
    return res


def failure_lines(out, err="", n=5):
    keep = []
    for l in (out + "\n" + err).splitlines():
        s = l.strip()
        if s.startswith(("FAILED ", "ERROR ")) or re.match(r"^/.*:\d+: \w*(Error|Exception)", s) or \
                re.match(r"^E\s+", s) or "Error:" in s and not s.startswith(("=", "_")):
            if s not in keep:
                keep.append(s)
    return tail("\n".join(keep[:n * 2]), n) if keep else tail(out + "\n" + err, n)


def env_for(copy):
    return dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1")


def fresh_base():
    """The clean git worktree of HEAD shared with check.py (kept between runs). Returns an error or None."""
    if os.path.isfile(os.path.join(BASE, ".git")):
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)
        return None
    sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune" % (BASE, BASE))
    rc, _, err = sh("git worktree add --detach %s HEAD -q" % BASE)
    return None if rc == 0 else (err.strip()[:200] or "git worktree add failed")


def suite_roots(copy):
    for d in ("tests", "test", "testing"):
        if os.path.isdir(os.path.join(copy, d)):
            return [d]
    return []


def baseline(roots):
    """(result dict in check.py's SUITE_CACHE format, whether it came from the cache, output of the run)."""
    key = sh("git rev-parse HEAD", timeout=10)[1].strip() + ":" + " ".join(roots)
    try:
        cached = json.load(open(SUITE_CACHE))
        if cached.get("key") == key:
            return cached, True, ""
    except (OSError, ValueError):
        pass
    cmd = "timeout %d python3 -s -m pytest %s %s%s" % (SUITE_TIMEOUT, " ".join(roots), PYTEST_FLAGS, SUITE_EXTRA)
    t0 = time.time()
    rc, out, err = sh(cmd, cwd=BASE, timeout=SUITE_TIMEOUT + 10, env=env_for(BASE))
    secs = time.time() - t0
    sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)     # files the tests created
    res = {"key": key, "secs": round(secs, 1), "rc": rc}
    if rc in (-9, 124):
        res["status"] = "slower than %ds" % SUITE_TIMEOUT
    elif rc in (0, 1):
        res["status"] = "ok"
        res["failed"] = sorted(failed_ids(out))
        res["reasons"] = {k: v[:110] for k, v in list(reasons(out).items())[:SHOW_FAILED]}
        res["summary"] = last_line(out)
    else:
        res["status"] = "pytest exit %d" % rc
        res["summary"] = tail(out + "\n" + err, 3)
    try:
        json.dump(res, open(SUITE_CACHE, "w"))
    except OSError:
        pass
    return res, False, out


def is_test_path(p):
    name = os.path.basename(p)
    return (p.startswith(("tests/", "test/", "testing/")) or "/tests/" in p or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


def revert_source_edits():
    """The explorer must not change the code (sanity 2026-11-20: it overwrote source files with fragments). Until the
    executor's first check, put every changed tracked non-test file back to HEAD. Returns the reverted paths."""
    if os.path.exists(CHECK_RAN):
        return []
    rc, out, _ = sh("git diff HEAD --name-only", timeout=20)
    paths = [p for p in out.split("\n") if p.strip() and not is_test_path(p.strip())]
    for p in paths:
        sh("git checkout -q HEAD -- '%s'" % p.strip(), timeout=20)
    return [p.strip() for p in paths]


def issue_test_path():
    found = [p for p in (ISSUE_TEST, os.path.join(WS, ISSUE_TEST_WS)) if os.path.isfile(p)]
    return max(found, key=os.path.getmtime) if found else None


def passed_ok(rc, out):
    return rc == 0 and re.search(r"\b[1-9]\d* passed", out) is not None and "no tests ran" not in out


def run_issue_test(bt):
    dest_dir = "tests" if os.path.isdir(os.path.join(BASE, "tests")) else ""
    dest = os.path.join(dest_dir, "test_swe_issue.py") if dest_dir else "test_swe_issue.py"
    shutil.copyfile(bt, os.path.join(BASE, dest))
    try:
        cmd = "timeout %d python3 -s -m pytest %s %s" % (TEST_TIMEOUT, dest, PYTEST_FLAGS)
        return sh(cmd, cwd=BASE, timeout=TEST_TIMEOUT + 10, env=env_for(BASE))
    finally:
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)


def main():
    if not os.path.exists(START_FILE):
        try:
            open(START_FILE, "w").write(str(START))
        except OSError:
            pass
    os.chdir(WS)
    reverted = revert_source_edits()
    if reverted:
        print("UNDONE: you changed %s. Exploring never changes the code: these files are back as they were. The "
              "executor makes the fix later, from your findings." % ", ".join(reverted[:5]))
    err = fresh_base()
    if err:
        print("SUITE: could not build a clean copy of the code (%s)" % err)
        print("NEXT: go on without the suite result.")
        return

    roots = suite_roots(BASE)
    print("=== FULL TEST SUITE (the existing tests, on the code before any change, run like the grader runs tests)")
    if not roots:
        print("no tests/ folder: there is no test suite to run")
    else:
        res, cached, _ = baseline(roots)
        if res.get("status") != "ok":
            print("not usable (%s)%s" % (res.get("status"), ("\n" + res["summary"]) if res.get("summary") else ""))
            print("The executor's check will run the closest test files instead.")
        else:
            failed = res.get("failed", [])
            print("%s (%.0fs%s)" % (res.get("summary", ""), res.get("secs", 0), ", saved result" if cached else ""))
            if failed:
                print("%d test(s) already fail before any change. The hidden tests are not in the repository, so "
                      "these are environment failures, not the issue; the check ignores them:" % len(failed))
                why = res.get("reasons", {})
                for nid in failed[:SHOW_FAILED]:
                    print("    " + nid[:140] + (" - " + why[nid] if why.get(nid) else ""))
                if len(failed) > SHOW_FAILED:
                    print("    ... and %d more" % (len(failed) - SHOW_FAILED))
            else:
                print("No existing test fails before any change: the hidden tests are not in the repository, so the "
                      "failing test must be the behaviour test.")

    print("=== BEHAVIOUR TEST (on the code before any change, run like the grader runs the hidden tests)")
    bt = issue_test_path()
    if not bt:
        print("not written yet: write it with run_command: cat > %s <<'EOF' ... EOF" % ISSUE_TEST)
        print("NEXT: read the code, then write the behaviour test and run this script again.")
        return
    rc, _, cerr = sh("python3 -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], \"exec\")' %s" % bt,
                     timeout=20)
    if rc != 0:
        print("%s does not compile:\n%s" % (bt, tail(cerr, 3)))
        print("NEXT: write the whole corrected test file with cat > %s <<'EOF' and run this script again." % ISSUE_TEST)
        return
    if left() < TEST_TIMEOUT + 5:
        print("not run (no time left in this call): run this script again.")
        return
    rc, out, err = run_issue_test(bt)
    if rc == 5:
        print("collects no tests (%s)" % last_line(out))
        print("NEXT: name the test functions test_... at the top level of the file, then run this script again.")
    elif passed_ok(rc, out):
        print("PASSES (%s), so it does not test the issue: the hidden tests fail before the real fix." % last_line(out))
        print("NEXT: make its asserts check the exact new behaviour, names or messages the issue asks for, write the "
              "whole file again with cat > %s <<'EOF', and run this script again." % ISSUE_TEST)
    elif rc in (-9, 124):
        print("timed out after %ss: the test or the code it calls hangs." % TEST_TIMEOUT)
        print("NEXT: make the test call the code the way the issue shows, with small inputs.")
    elif re.search(r"ERROR collecting|ImportError while importing|errors? during collection", out + err):
        print("BROKEN: the test file itself cannot be loaded (%s):\n%s" % (last_line(out), failure_lines(out, err, 5)))
        print("NEXT: this is a mistake in the test, not the issue, unless the missing name is exactly the one the "
              "issue adds. Import the package the way the existing tests do, write the whole file again with "
              "cat > %s <<'EOF', and run this script again." % ISSUE_TEST)
    else:
        print("FAILS (%s):\n%s" % (last_line(out), failure_lines(out, err, 5)))
        print("NEXT: if this failure is the one the issue describes (a wrong value, a missing name or parameter the "
              "issue adds, the reported error), the failing test is pinned down: give your answer. If it fails "
              "because of a mistake in the test itself (SyntaxError, NameError, a wrong import or fixture), fix the "
              "test with cat > %s <<'EOF' and run this script again." % ISSUE_TEST)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:      # never crash: always give the model a usable answer
        print("SUITE: ERROR (%s: %s)" % (type(exc).__name__, str(exc)[:160]))
        print("NEXT: go on without the suite result.")
