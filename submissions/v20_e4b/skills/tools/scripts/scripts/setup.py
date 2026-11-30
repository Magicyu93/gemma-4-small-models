"""v20 setup (v19 + a later run prints where the task stands, for an agent that restarted with a clean history;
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
import importlib.util
import json
import os
import re
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WS = "/workspace"
LIB = "/usr/local/lib/swe"
STATE = "/tmp/swe"
BASE = os.path.join(STATE, "base")
SUITE_JSON = os.path.join(STATE, "suite.json")
SUITE_SECS = 40
EXAMPLES = 2
COMMANDS = ["search", "view", "tests", "review", "pytest", "grep", "repro"]
# v19: the last line of the setup output is what the coder acts on first. Offline, on the coder's first response for
# all 129 statements: this line -> the statement's example run as given in 7 and 5 of 11 tasks, 0 of 113 tasks
# without an example wrote a script; the same instruction only in the coder prompt -> 0 of 11.
NEXT = ("[next: if the issue contains a Python example, run it now with repro <<'EOF' ... EOF; if it has none, "
        "find the code]")
OUTCOME = re.compile(r"^(\S+::\S.*?) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")


def install():
    os.makedirs(LIB, exist_ok=True)
    os.makedirs(STATE, exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "swe.py"), os.path.join(LIB, "swe.py"))
    for c in COMMANDS:
        dest = os.path.join("/usr/local/bin", c)
        with open(dest, "w") as f:
            f.write('#!/bin/sh\nexec python3 -I -B %s/swe.py %s "$@"\n' % (LIB, c))
        os.chmod(dest, 0o755)
    if not os.path.exists(os.path.join(STATE, "start")):
        with open(os.path.join(STATE, "start"), "w") as f:
            f.write(str(time.time()))
    if not os.path.exists(SUITE_JSON):       # a later run prints its own first line (v20)
        print("Installed shell commands for run_command: search, view, tests, review.")


def fresh_base():
    """A clean copy of the original code (HEAD) in /tmp/swe/base, rebuilt after the suite wrote into it."""
    shutil.rmtree(BASE, ignore_errors=True)
    os.makedirs(BASE, exist_ok=True)
    r = subprocess.run("git archive HEAD | tar -x -C %s" % BASE, shell=True, cwd=WS, capture_output=True,
                       timeout=60)
    return r.returncode == 0


def run_suite():
    """Returns the result dict (also saved to SUITE_JSON)."""
    if not fresh_base():
        return {"status": "nocopy"}
    roots = [d for d in ("tests", "test", "testing") if os.path.isdir(os.path.join(BASE, d))][:1]
    if not roots:
        return {"status": "notests"}
    out_path = os.path.join(STATE, "suite.out")
    cmd = ["timeout", str(SUITE_SECS), "python3", "-s", "-m", "pytest", roots[0], "-v", "-rfE", "--tb=no",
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
                       text=True, timeout=60)
    return r.stdout


def mark_attempt():
    """v20: an attempt starts when setup has answered: its clock restarts and the repeat notices are forgotten."""
    with open(os.path.join(STATE, "attempt"), "w") as f:
        f.write(str(time.time()))
    for name in ("seen",):
        try:
            os.remove(os.path.join(STATE, name))
        except OSError:
            pass
    try:
        rs = json.load(open(os.path.join(STATE, "restart.json")))
    except (OSError, ValueError):
        rs = {}
    rs["pending"], rs["refusals"] = False, 0
    with open(os.path.join(STATE, "restart.json"), "w") as f:
        json.dump(rs, f)


def main():
    install()
    try:
        res = json.load(open(SUITE_JSON))
        saved = True
    except (OSError, ValueError):
        res, saved = run_suite(), False
    if not saved:
        report(res, saved)
        print("All installed.")
        print(NEXT)
    else:
        # v20: a later run means the agent starts again with a clean history: say where the task stands
        n = len(res.get("failed", []))
        print("The commands search, view, tests, review and repro are installed; run them with run_command."
              + (" %d existing test(s) already fail before any change (not caused by you)." % n if n else ""))
        print(swe("resume").rstrip("\n"))
    mark_attempt()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:                                   # never crash: the commands may already be installed
        print("Setup note: the test suite step failed (%s: %s); the commands search, view, tests and review are "
              "installed." % (type(exc).__name__, str(exc)[:120]))
        print("All installed.")
        print(NEXT)
        try:
            mark_attempt()
        except Exception:
            pass
