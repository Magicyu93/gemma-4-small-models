"""The planner's repro run (v14): runs /tmp/repro.py on a clean copy of the original code. No arguments.

/tmp/repro.py is a short plain Python script (never a file in the repository, never a pytest test) that calls the
code the way the issue shows and asserts the behaviour the issue asks for: it should fail on the original code and
pass once the fix is in. It must run against the code under test, so it runs inside the clean copy /tmp/.swe_base
(shared with suite.py and check.py) with PYTHONPATH = that copy and PYTHONSAFEPATH=1. Run plainly with
`python3 /tmp/repro.py`, the script's folder /tmp comes first on sys.path and `import <package>` loads the released
copy in site-packages instead (docs/sandbox_env_and_verify_import.md).

check.py runs the same script on the clean copy and on the patched copy, and uses it as a gate only when it fails on
the original code for a reason other than a mistake in the script (verdict() below, kept in step with check.py).
Like suite.py, it puts back any source file changed before the executor's first check.
Self-contained on purpose (skill scripts run as a single file).
"""
import os
import re
import subprocess
import time

START = time.time()
WS = "/workspace"
DEADLINE = 120
REPRO = "/tmp/repro.py"
REPRO_TIMEOUT = 30
BASE = "/tmp/.swe_base"
CHECK_RAN = "/tmp/.swe_check_ran"
BROKEN_TYPES = {"SyntaxError", "IndentationError", "TabError", "NameError", "UnboundLocalError"}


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


def tail(text, n=6, width=220):
    lines = [l.rstrip()[:width] for l in text.strip().splitlines() if l.strip()]
    return "\n".join("    " + l for l in lines[-n:])


def is_test_path(p):
    name = os.path.basename(p)
    return (p.startswith(("tests/", "test/", "testing/")) or "/tests/" in p or name.startswith("test_")
            or name.endswith("_test.py") or name == "conftest.py")


def revert_source_edits():
    """Nothing may change the code before the executor: put changed tracked non-test files back to HEAD."""
    if os.path.exists(CHECK_RAN):
        return []
    rc, out, _ = sh("git diff HEAD --name-only", timeout=20)
    paths = [p.strip() for p in out.split("\n") if p.strip() and not is_test_path(p.strip())]
    for p in paths:
        sh("git checkout -q HEAD -- '%s'" % p, timeout=20)
    return paths


def fresh_base():
    if os.path.isfile(os.path.join(BASE, ".git")):
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)
        return None
    sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune" % (BASE, BASE))
    rc, _, err = sh("git worktree add --detach %s HEAD -q" % BASE)
    return None if rc == 0 else (err.strip()[:200] or "git worktree add failed")


def run_repro(copy):
    """(exit code, stdout + stderr) of /tmp/repro.py run against the code in copy."""
    env = dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    rc, out, err = sh("timeout %d python3 -s %s" % (REPRO_TIMEOUT, REPRO), cwd=copy, timeout=REPRO_TIMEOUT + 10, env=env)
    return rc, (out + "\n" + err).strip()


def error_line(text):
    """The last 'SomeError: message' line of a traceback, or ''."""
    for line in reversed(text.splitlines()):
        s = line.strip()
        if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Warning|Interrupt)\b(:|$)", s) or s.startswith("AssertionError"):
            return s[:240]
    return ""


def verdict(rc, text):
    """passes | timeout | broken | fails  (fails = reproduces the issue, unless the error is the script's own)."""
    if rc == 0:
        return "passes"
    if rc in (124, -9):
        return "timeout"
    etype = error_line(text).split(":", 1)[0].split(".")[-1]
    return "broken" if etype in BROKEN_TYPES else "fails"


def main():
    os.chdir(WS)
    reverted = revert_source_edits()
    if reverted:
        print("UNDONE: %s had been changed. Nothing may change the code before the executor: these files are back "
              "as they were." % ", ".join(reverted[:5]))
    print("=== REPRO (%s, run on a clean copy of the original code)" % REPRO)
    if not os.path.isfile(REPRO):
        print("not written yet: write it with run_command: cat > %s <<'EOF' ... EOF" % REPRO)
        print("NEXT: write the repro script, then run this again.")
        return
    rc, _, err = sh("python3 -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], \"exec\")' %s" % REPRO,
                    timeout=20)
    if rc != 0:
        print("BROKEN: the script does not compile:\n%s" % tail(err, 3))
        print("NEXT: write the whole corrected script with cat > %s <<'EOF' and run this again." % REPRO)
        return
    err = fresh_base()
    if err:
        print("could not build a clean copy of the code (%s)" % err)
        print("NEXT: go on without the repro.")
        return
    try:
        rc, text = run_repro(BASE)
    finally:
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)
    v = verdict(rc, text)
    eline = error_line(text)
    if v == "passes":
        print("NOT REPRODUCED: it passes on the original code (exit 0), so it does not show the issue.")
        if text:
            print("  output:\n%s" % tail(text, 4))
        print("NEXT: make its assert check the exact behaviour, name, value or message the issue asks for, write the "
              "whole script again with cat > %s <<'EOF', and run this again." % REPRO)
    elif v == "timeout":
        print("TIMED OUT after %ss: the script or the code it calls hangs." % REPRO_TIMEOUT)
        print("NEXT: call the code the way the issue shows, with small inputs, and run this again.")
    elif v == "broken":
        print("BROKEN: it fails because of a mistake in the script itself: %s\n%s" % (eline, tail(text, 5)))
        print("NEXT: fix the script (names, imports, calls), write it again with cat > %s <<'EOF', and run this "
              "again." % REPRO)
    else:
        print("REPRODUCED: it fails on the original code with: %s\n%s" % (eline or "exit %d" % rc, tail(text, 5)))
        extra = ""
        if eline.split(":", 1)[0].split(".")[-1] in ("ImportError", "ModuleNotFoundError", "AttributeError"):
            extra = (" An %s is a mistake in the script unless the missing name is exactly the one the issue adds."
                     % eline.split(":", 1)[0].split(".")[-1])
        print("NEXT: if this is the failure the issue describes, the issue is confirmed: give your answer.%s "
              "Otherwise fix the script and run this again." % extra)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:      # never crash: always give the model a usable answer
        print("REPRO: ERROR (%s: %s)" % (type(exc).__name__, str(exc)[:160]))
        print("NEXT: go on without the repro.")
