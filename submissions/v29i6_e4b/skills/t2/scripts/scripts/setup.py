"""v24 setup for one of two attempts (TREE below; built by scripts/v24/build.py): makes this attempt's copy of the
repository in /workspace/<TREE> and tells the agent to work there. Based on the v20 setup (v19 + a later run prints where the task stands, for an agent that restarted with a clean history;
every run starts a new attempt clock): installs the agent's shell commands (swe.py) into /usr/local/bin, records the start time, and runs the
existing test suite once on the unchanged code so the agent sees how this repo's test results look.

Run once with run_skill_script (skill_name scripts, file_path scripts/setup.py, no other arguments: calls with a
list argument lost skill_name in 32/54 calls in v11-v13). ADK runs it from a temporary copy of the skill folder,
so swe.py sits next to this file. The sandbox runs as root; /usr/local/bin is first on PATH.

Suite (v18): the test folder on a clean copy of HEAD (/tmp/swe/base, the copy swe.py `tests` uses), with the grader's
import mode, capped at SUITE_SECS (base suites: median 10 s, requests 114 s, httpx 64 s). The result is saved in
/tmp/swe/suite.json; `tests` uses it to tell old failures from new ones without rerunning them. A second call
(the coder's fallback) prints the saved result instead of running the suite again.
"""
import fcntl
import importlib.util
import json
import os
import re
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TREE = "w2"                             # this attempt's copy of the repository: /workspace/w2
def sandbox_paths():
    """(workspace, tmp, bin, lib) of this task's sandbox. With the Docker sandbox: /workspace, /tmp, /usr/local/bin,
    /usr/local/lib/swe. Without a Docker daemon (the harness's subprocess sandbox, e.g. in a Kaggle notebook) each task
    has a folder with workspace/, tmp/ and venv/; the harness sets TMPDIR to its tmp/ and rewrites /workspace, /tmp and
    /usr/local/bin in shell command lines only, not inside a script, so the script has to find the folder itself."""
    tmp = os.path.realpath(os.environ.get("TMPDIR") or "/tmp")
    root = os.path.dirname(tmp)
    if os.path.basename(tmp) == "tmp" and root != "/" and os.path.isdir(os.path.join(root, "workspace")):
        vbin = os.path.join(root, "venv", "bin")
        return (os.path.join(root, "workspace"), tmp, vbin if os.path.isdir(vbin) else "/usr/local/bin",
                os.path.join(root, "swe_lib"))
    return "/workspace", "/tmp", "/usr/local/bin", "/usr/local/lib/swe"


WS, TMP, BIN, LIB = sandbox_paths()
STATE = TMP + "/swe"                         # shared: clock, suite result
MINE = TMP + "/swe_" + TREE                   # this attempt's own state (swe.py uses the same folder)
COPY = os.path.join(WS, TREE)
BASE = os.path.join(STATE, "suite_base")
SUITE_JSON = os.path.join(STATE, "suite.json")
SUITE_SECS = 40
EXAMPLES = 2
COMMANDS = ["search", "view", "tests", "review", "pytest", "grep", "repro", "choose"]
# v19: the last line of the setup output is what the coder acts on first. Offline, on the coder's first response for
# all 129 statements: this line -> the statement's example run as given in 7 and 5 of 11 tasks, 0 of 113 tasks
# without an example wrote a script; the same instruction only in the coder prompt -> 0 of 11.
NEXT = ("[next: if the issue contains a Python example, run it now: run_command with command cd %s && repro <<'EOF' "
        "... EOF; if it has none, find the code: run_command with command cd %s && search and 2-8 names from the "
        "issue]" % (TREE, TREE))
BIG_MB = 1200
COPIES = ('w1', 'w2')
EXCL = " ".join("--exclude=./" + t for t in COPIES)
WHERE = ("Your own copy of the repository is the folder %s. Start every command with `cd %s && `, for example "
         "cd %s && view %s/FILE 10 60. In edit_file, file paths start with %s/." % (TREE, TREE, TREE, TREE, TREE))
OUTCOME = re.compile(r"^(\S+::\S.*?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")


def install():
    os.makedirs(LIB, exist_ok=True)
    os.makedirs(STATE, exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "swe.py"), os.path.join(LIB, "swe.py"))
    for c in COMMANDS:
        dest = os.path.join(BIN, c)
        with open(dest, "w") as f:
            f.write('#!/bin/sh\nexec python3 -I -B "%s/swe.py" %s "$@"\n' % (LIB, c))
        os.chmod(dest, 0o755)
    if not os.path.exists(os.path.join(STATE, "start")):
        with open(os.path.join(STATE, "start"), "w") as f:
            f.write(str(time.time()))
    open(os.path.join(STATE, "twins"), "w").close()          # swe.py: commands only run inside w1 or w2
    try:                                                      # git in /workspace must not see the copies
        ex = os.path.join(WS, ".git", "info", "exclude")
        have = open(ex).read() if os.path.exists(ex) else ""
        if "/w1/" not in have:
            os.makedirs(os.path.dirname(ex), exist_ok=True)
            with open(ex, "a") as f:
                f.write("\n" + "".join("/%s/\n" % t for t in COPIES))
    except OSError:
        pass


def make_copy():
    """This attempt's own full copy of the repository (with its .git), made once from the unchanged /workspace."""
    if os.path.isdir(os.path.join(COPY, ".git")):
        return True
    if TREE != "w1":                    # a very large repository gets one attempt only (the local ones: 37-250 MB)
        try:
            mb = int(subprocess.run("du -sm %s ." % EXCL, shell=True, cwd=WS, capture_output=True,
                                    text=True, timeout=60).stdout.split()[0])
        except (ValueError, IndexError, OSError, subprocess.TimeoutExpired):
            mb = 0
        if mb > BIG_MB:
            return False
    os.makedirs(COPY, exist_ok=True)
    try:
        r = subprocess.run("tar -C %s %s -cf - . | tar -C %s -xf -" % (WS, EXCL, COPY), shell=True,
                           capture_output=True, timeout=150)
        ok = r.returncode in (0, 1)        # 1: tar's "file changed as we read it" warning, the copy is made
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not os.path.isdir(os.path.join(COPY, ".git")):     # no tar: copy with Python
        shutil.rmtree(COPY, ignore_errors=True)
        try:
            shutil.copytree(WS, COPY, symlinks=True, ignore=lambda d, names: [n for n in names if d == WS and n in COPIES])
            ok = True
        except (OSError, shutil.Error):
            ok = os.path.isdir(os.path.join(COPY, ".git"))
    subprocess.run("git checkout -q -- . 2>/dev/null; true", shell=True, cwd=COPY, capture_output=True, timeout=60)
    return ok and os.path.isdir(os.path.join(COPY, ".git"))


def fresh_base():
    """A clean copy of the original code (HEAD) in /tmp/swe/base, rebuilt after the suite wrote into it."""
    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE, exist_ok=True)
    r = subprocess.run("git archive HEAD | tar -x -C %s" % BASE, shell=True, cwd=WS, capture_output=True,
                       timeout=60)
    return r.returncode == 0


def test_roots(base):
    """The folder whose tests the suite step runs: a top-level tests/ (test/, testing/) when there is one, else the
    tests folder inside the package that holds the most test files (rich/tests, src/pkg/tests, pkg/_tests: the layout
    of many scientific packages; none of fastapi, rich, requests, httpx has it)."""
    top = [d for d in ("tests", "test", "testing") if os.path.isdir(os.path.join(base, d))]
    if top:
        return top[:1]
    skip = {"node_modules", "build", "dist", "venv", "docs", "doc", "examples", "site-packages"} | set(COPIES)
    found = []
    for dirpath, dirs, files in os.walk(base):
        rel = os.path.relpath(dirpath, base)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in skip)
        for d in list(dirs):
            if d in ("tests", "test", "testing", "_tests", "unit_tests", "unittests"):
                n = sum(1 for _, _, fs in os.walk(os.path.join(dirpath, d))
                        for f in fs if f.endswith(".py") and (f.startswith("test_") or f.endswith("_test.py")))
                if n:
                    found.append((n, -depth, d if rel == "." else os.path.join(rel, d)))
                dirs.remove(d)
        if depth >= 3:
            dirs[:] = []
    found.sort(reverse=True)
    return [found[0][2]] if found else []


def run_suite():
    """Returns the result dict (also saved to SUITE_JSON)."""
    if not fresh_base():
        return {"status": "nocopy"}
    roots = test_roots(BASE)
    if not roots:
        return {"status": "notests"}
    out_path = os.path.join(STATE, "suite.out")
    cmd = ["timeout", "-s", "INT", "-k", "5", str(SUITE_SECS), "python3", "-s", "-m", "pytest", roots[0], "-v", "-rfE", "--tb=no", "--durations=60",
           "--no-header", "-p", "no:cacheprovider", "-p", "no:randomly", "--continue-on-collection-errors",
           "--import-mode=prepend"]
    if importlib.util.find_spec("pytest_timeout") is not None:
        cmd.append("--timeout=5")
    env = dict(os.environ, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", COLUMNS="250")
    t0 = time.time()
    with open(out_path, "w") as out:
        try:
            rc = subprocess.run(cmd, cwd=BASE, stdout=out, stderr=subprocess.STDOUT, env=env,
                                timeout=SUITE_SECS + 15).returncode
        except subprocess.TimeoutExpired:
            rc = 124
    secs = time.time() - t0
    text = open(out_path, errors="replace").read()
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    failed, reasons = [], {}
    for line in text.splitlines():
        m = OUTCOME.match(line)
        if m:
            kind = m.group(2)
            key = "passed" if kind in ("PASSED", "XPASS") else "skipped" if kind in ("SKIPPED", "XFAIL") else "failed"
            counts[key] += 1
            if key == "failed" and m.group(1) not in failed:
                failed.append(m.group(1))
        elif line.startswith(("FAILED ", "ERROR ")):          # short summary: reasons and collection errors
            nid, _, why = line.split(" ", 1)[1].partition(" - ")
            nid = nid.strip()
            if nid not in failed:
                failed.append(nid)
                if "::" not in nid:
                    counts["failed"] += 1
            if why.strip():
                reasons[nid] = why.strip()[:110]
    summary = ""
    for line in reversed(text.splitlines()):
        if re.search(r"\d+ (passed|failed|error|skipped)|no tests ran", line):
            summary = line.strip("= ").strip()
            break
    res = {"status": "ok", "root": roots[0], "secs": round(secs, 1), "rc": rc, "complete": rc in (0, 1),
           "summary": summary, "counts": counts, "failed": failed,
           "examples": [(f, reasons.get(f, "")) for f in failed[:EXAMPLES]]}
    if rc not in (0, 1) and not any(counts.values()):
        res["status"] = "slow" if rc in (124, -9, 137) else "error"
        res["tail"] = [l[:160] for l in text.strip().splitlines()[-4:]]
    fresh_base()                                               # drop files the tests wrote
    with open(SUITE_JSON, "w") as f:
        json.dump(res, f)
    return res


def report(res, saved=False):
    head = "=== Existing tests on the unchanged code, run the way the grader runs them"
    st = res.get("status")
    if st == "notests":
        print(head + ": this repository has no tests folder.")
        return
    if st == "nocopy":
        print(head + ": could not make a copy of the code, so the suite did not run.")
        return
    root = res.get("root", "tests")
    if st == "slow":
        print(head + ": the suite in %s/ is too slow to run whole (stopped after %d s)." % (root, SUITE_SECS))
    elif st == "error":
        print(head + ": pytest could not run %s/ (exit %s):" % (root, res.get("rc")))
        for l in res.get("tail", []):
            print("  " + l)
    else:
        c = res["counts"]
        if res.get("complete") and res.get("summary"):
            line = res["summary"]
        else:
            line = "%d passed, %d failed, %d skipped so far (stopped after %d s, the whole suite is slower)" % (
                c["passed"], c["failed"], c["skipped"], SUITE_SECS)
        print("%s (python3 -m pytest %s%s):" % (head, root, ", saved result" if saved else ""))
        print(line)
        n = len(res.get("failed", []))
        if n:
            print("%d test(s) already fail before any change, so they are not caused by you. For example:" % n)
            for nid, why in res.get("examples", []):
                print("  FAILED %s%s" % (nid[:120], " - " + why if why else ""))
        else:
            print("No test fails before any change.")
    print("A test id looks like %s/test_x.py::test_name. tests runs the tests related to your change; "
          "tests followed by a test file or test id runs just that." % root)
    print("search --tests followed by names from the issue finds the tests that use that code.")


def swe(*args):
    """Run one of swe.py's commands that has no shell wrapper (resume) and return its output."""
    r = subprocess.run(["python3", "-I", "-B", os.path.join(LIB, "swe.py")] + list(args), capture_output=True,
                       text=True, timeout=60, cwd=COPY, env=dict(os.environ, SWE_TREE=TREE))
    return r.stdout


def mark_attempt():
    """v20: an attempt starts when setup has answered: its clock restarts and the repeat notices are forgotten."""
    os.makedirs(MINE, exist_ok=True)
    with open(os.path.join(MINE, "attempt"), "w") as f:
        f.write(str(time.time()))
    for name in ("seen",):
        try:
            os.remove(os.path.join(MINE, name))
        except OSError:
            pass


def main():
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "setup.lock"), "w") as lock:   # the two attempts start together: one installs and
        fcntl.flock(lock, fcntl.LOCK_EX)                         # runs the suite, the other waits for its result
        install()
        copied = make_copy()
        try:
            res = json.load(open(SUITE_JSON))
        except (OSError, ValueError):
            res = run_suite()
    first = not os.path.exists(os.path.join(MINE, "attempt"))
    if os.path.exists(os.path.join(STATE, "picked")):
        print("The task is finished: a patch is chosen. Reply with the single word DONE.")
        return
    if not copied:
        # no copy (a very large repository, or the copy failed): this attempt ends here, the other one goes on
        print("This attempt is not needed for this repository. Do not call any tool. Reply with the single word DONE.")
        return
    if first:
        report(res, False)
        print("All installed.")
        print(WHERE)
        print(NEXT)
    else:
        # a later run means the agent starts again with a clean history: say where the task stands
        n = len(res.get("failed", []))
        print("The commands search, view, tests, review and repro are installed; run them with run_command."
              + (" %d existing test(s) already fail before any change (not caused by you)." % n if n else ""))
        print(WHERE)
        print(swe("resume").rstrip("\n"))
    mark_attempt()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:                                   # never crash: the commands may already be installed
        print("Setup note: the test suite step failed (%s: %s); the commands search, view, tests and review are "
              "installed." % (type(exc).__name__, str(exc)[:120]))
        print("All installed.")
        print(WHERE)
        print(NEXT)
        try:
            mark_attempt()
        except Exception:
            pass
