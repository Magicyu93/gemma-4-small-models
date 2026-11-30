"""v15 repro runner with call tracing (installed as /tmp/trace.py; check.py imports the same file).

Planner use:  python3 /tmp/trace.py
  Runs /tmp/repro.py on a clean copy of the original code (/tmp/.swe_base, PYTHONPATH = the copy, PYTHONSAFEPATH=1,
  so `import <package>` loads the code under test, not the released copy in site-packages) while recording which
  functions of the repository ran. It reports:
    RESULT  REPRODUCED | NOT REPRODUCED | SELF-ERROR | MISSING NAME | TIMED OUT | BROKEN
    REACH   for each todo item of /tmp/todo.md (`FILE` `NAME`): whether that code ran
    the repository functions that ran, and the script's printed output
  and a NEXT line. Goal: a repro that runs the code the fix changes (localize), shows what it does wrong (diagnose)
  and fails until the fix is in (validate).

Library use (check.py):  run(copy, targets) -> dict; classify(res) -> verdict string; read_targets(); reach(res, targets)

Why each verdict (measured on v14, 2026-11-21, against the reference fixes): 46 of 96 repros failed both before and
after the reference fix, 31 of them with the error raised in the script's own code (SELF-ERROR here); 78 of 96
printed the same output with and without the reference fix (they never ran the changed code: REACH here).
Self-contained: standard library only.
"""
import json
import os
import re
import subprocess
import sys
import time

WS = "/workspace"
REPRO = "/tmp/repro.py"
TODO = "/tmp/todo.md"
BASE = "/tmp/.swe_base"
CHECK_RAN = "/tmp/.swe_check_ran"
REPRO_TIMEOUT = 30
BROKEN_TYPES = {"SyntaxError", "IndentationError", "TabError"}

# Runs inside the child python: argv = copy, repro, out.json. Records repository calls via sys.setprofile and where
# an uncaught exception came from, prints a traceback without the wrapper's own frames, exits with the script's code.
WRAPPER = r'''
import sys, os, json, runpy, traceback, threading
copy, repro, outp = sys.argv[1], sys.argv[2], sys.argv[3]
sys.argv = [repro]
pref = copy.rstrip("/") + "/"
calls = {}
def prof(frame, event, arg):
    if event == "call":
        co = frame.f_code
        fn = co.co_filename
        if fn.startswith(pref):
            k = (fn[len(pref):], getattr(co, "co_qualname", co.co_name), co.co_firstlineno)
            calls[k] = calls.get(k, 0) + 1
info = {"exc": None}
def dump():
    try:
        with open(outp, "w") as f:
            json.dump({"calls": [[a, b, c, n] for (a, b, c), n in calls.items()], "exc": info["exc"]}, f)
    except Exception:
        pass
code = 0
sys.setprofile(prof)
threading.setprofile(prof)
try:
    runpy.run_path(repro, run_name="__main__")
except SystemExit as e:
    sys.setprofile(None)
    if e.code is None:
        code = 0
    elif isinstance(e.code, int):
        code = e.code
    else:
        print(e.code, file=sys.stderr)
        code = 1
except BaseException as e:
    sys.setprofile(None)
    frames = traceback.extract_tb(e.__traceback__)
    mine = [f for f in frames if f.filename == repro or f.filename.startswith(pref)]
    deep = mine[-1] if mine else (frames[-1] if frames else None)
    where = "other"
    if deep is not None:
        where = "repro" if deep.filename == repro else ("package" if deep.filename.startswith(pref) else "other")
    info["exc"] = {"type": type(e).__name__, "msg": str(e)[:400], "where": where,
                   "file": (deep.filename[len(pref):] if deep is not None and deep.filename.startswith(pref)
                            else (deep.filename if deep is not None else "")),
                   "line": deep.lineno if deep is not None else 0,
                   "func": deep.name if deep is not None else "",
                   "src": (deep.line or "") if deep is not None else "",
                   "raised_in_lib": bool(frames) and not (frames[-1].filename == repro or frames[-1].filename.startswith(pref))}
    shown = [f for f in frames if not (f.filename.endswith("runpy.py") or "runpy" in f.filename or f.filename == "<string>"
             or f.filename.endswith(".swe_trace_wrapper.py"))]
    sys.stderr.write("Traceback (most recent call last):\n" + "".join(traceback.format_list(shown[-8:]))
                     + "".join(traceback.format_exception_only(type(e), e)))
    code = 1
finally:
    sys.setprofile(None)
    threading.setprofile(None)
dump()
try:
    sys.stdout.flush()
    sys.stderr.flush()
except Exception:
    pass
os._exit(code)
'''


def sh(cmd, cwd=WS, timeout=60, env=None):
    try:
        r = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return -9, out, "timed out after %ss" % timeout


def is_test_path(p):
    name = os.path.basename(p)
    return (p.startswith(("tests/", "test/", "testing/")) or "/tests/" in p or "/test/" in p
            or name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py")


def fresh_base():
    """Clean copy of HEAD at BASE (shared with suite.py and check.py). None or an error text."""
    if os.path.isfile(os.path.join(BASE, ".git")):
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)
        return None
    sh("git worktree remove --force %s 2>/dev/null; rm -rf %s; git worktree prune" % (BASE, BASE))
    rc, _, err = sh("git worktree add --detach %s HEAD -q" % BASE)
    return None if rc == 0 else (err.strip()[:200] or "git worktree add failed")


def normalize(text, copy):
    """Output with run-specific parts removed, so the runs on two copies can be compared."""
    t = text.replace(copy.rstrip("/") + "/", "").replace(copy, "")
    t = re.sub(r"0x[0-9a-fA-F]{4,}", "0x?", t)
    t = re.sub(r"\b\d+\.\d+s\b", "?s", t)
    return t.strip()


def run(copy, timeout=REPRO_TIMEOUT):
    """Run REPRO against the code in copy with tracing. Returns
    {rc, out (stdout+stderr), stdout, exc (dict or None), calls [[file, qualname, line, n]], timeout}."""
    outp = "/tmp/.swe_trace_%d.json" % os.getpid()
    wrap = "/tmp/.swe_trace_wrapper.py"
    with open(wrap, "w") as f:
        f.write(WRAPPER)
    try:
        os.remove(outp)
    except OSError:
        pass
    env = dict(os.environ, PYTHONPATH=copy, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    rc, out, err = sh("timeout %d python3 -s %s %s %s %s" % (timeout, wrap, copy, REPRO, outp), cwd=copy,
                      timeout=timeout + 10, env=env)
    data = {}
    try:
        data = json.load(open(outp))
    except (OSError, ValueError):
        pass
    calls = [c for c in data.get("calls", []) if not is_test_path(c[0])]
    return {"rc": rc, "out": (out + ("\n" if out and err else "") + err).strip(), "stdout": out,
            "exc": data.get("exc"), "calls": calls, "timeout": rc in (124, -9, 137)}


def error_line(text):
    for line in reversed(text.splitlines()):
        s = line.strip()
        if re.match(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Warning|Interrupt)\b(:|$)", s) or s.startswith("AssertionError"):
            return s[:240]
    return ""


def classify(res):
    """passes | timeout | broken | env-error | self-error | missing-name | reproduced"""
    if res["timeout"]:
        return "timeout"
    if res["rc"] == 0:
        return "passes"
    exc = res.get("exc") or {}
    etype = exc.get("type") or error_line(res["out"]).split(":", 1)[0].split(".")[-1]
    if etype in BROKEN_TYPES:
        return "broken"
    if not exc:
        return "reproduced"            # non-zero exit without an exception: sys.exit(1) after a check
    if etype == "ModuleNotFoundError" and exc.get("where") != "repro":
        return "env-error"             # a dependency of the package is missing: not the issue
    if exc.get("where") == "repro":
        src = exc.get("src") or ""
        if etype == "AssertionError" or re.match(r"\s*(assert|raise)\b", src) or src.lstrip().startswith(("sys.exit", "exit(")):
            return "reproduced"        # the script's own check failed
        if etype in ("ImportError", "ModuleNotFoundError"):
            return "missing-name"
        return "self-error"            # TypeError/NameError/AttributeError... in the script's own code
    return "reproduced"                # raised in the package (or a library it calls)


def exc_signature(res):
    exc = res.get("exc") or {}
    msg = re.sub(r"/tmp/\.swe_\w+/?|/workspace/?", "", exc.get("msg") or "")[:120] if exc else ""
    return (exc.get("type"), msg, exc.get("where"), exc.get("line")) if exc else (None, res["rc"])


# ---------------------------------------------------------------- todo targets and reach
def read_targets(path=TODO):
    """[(item text, file, [names])] from the todo list's backticked `FILE` `NAME` items."""
    out = []
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return out
    for line in lines:
        m = re.match(r"^\s*(\d+)[.)]\s*(.*)$", line)
        if not m:
            continue
        ticks = re.findall(r"`([^`]+)`", m.group(2))
        files = [t.strip() for t in ticks if t.strip().endswith(".py") or ("/" in t and " " not in t.strip())]
        if not files:
            continue
        f = files[0].lstrip("./")
        names = []
        for t in ticks:
            t = t.strip()
            if t in files:
                continue
            for part in re.split(r"[.\s(),:=\[\]]+", t):
                if re.match(r"^[A-Za-z_]\w*$", part) and part not in ("self", "cls", "None", "True", "False", "def", "class", "return"):
                    names.append(part)
        out.append((line.strip(), f, names[:4]))
    return out[:12]


def reach(res, targets, copy=BASE):
    """[(item, file, status)] status: ran `qualname` (n calls) | file ran, not this name | not ran | new name"""
    rows = []
    for item, f, names in targets:
        in_file = [c for c in res["calls"] if c[0] == f]
        hit = [c for c in in_file if names and any(n in c[1].split(".") for n in names)]
        if hit:
            best = max(hit, key=lambda c: c[3])
            rows.append((item, f, "RAN `%s` (%d calls)" % (best[1], sum(c[3] for c in hit))))
            continue
        src = ""
        try:
            src = open(os.path.join(copy, f)).read()
        except OSError:
            pass
        if names and src and not any(re.search(r"\b%s\b" % re.escape(n), src) for n in names):
            rows.append((item, f, "NEW NAME (not in the file yet, cannot run before the fix)" if in_file or src else "NEW"))
        elif in_file:
            rows.append((item, f, "FILE RAN (%s) but not %s" % (", ".join("`%s`" % c[1] for c in sorted(in_file, key=lambda c: -c[3])[:3]),
                                                             " / ".join("`%s`" % n for n in names) or "the named code")))
        elif not src:
            rows.append((item, f, "NEW FILE" if not os.path.exists(os.path.join(copy, f)) else "NOT RUN"))
        else:
            rows.append((item, f, "NOT RUN"))
    return rows


def reached(rows):
    return any(r[2].startswith("RAN") for r in rows)


def ran_summary(res, targets, n=8):
    files = {t[1] for t in targets}
    calls = sorted(res["calls"], key=lambda c: (c[0] not in files, -c[3]))
    seen, out = set(), []
    for f, q, line, k in calls:
        if (f, q) in seen or q in ("<module>",) or q.startswith("<"):
            continue
        seen.add((f, q))
        out.append("%s:%d `%s`" % (f, line, q))
        if len(out) >= n:
            break
    return out


def tail(text, n=6, width=200):
    lines = [l.rstrip()[:width] for l in text.strip().splitlines() if l.strip()]
    return "\n".join("    " + l for l in lines[-n:])


# ---------------------------------------------------------------- planner report
def revert_source_edits():
    if os.path.exists(CHECK_RAN):
        return []
    rc, out, _ = sh("git diff HEAD --name-only", timeout=20)
    paths = [p.strip() for p in out.split("\n") if p.strip() and not is_test_path(p.strip())]
    for p in paths:
        sh("git checkout -q HEAD -- '%s'" % p, timeout=20)
    return paths


MOCK_RE = re.compile(r"\bmock\b|Mock|monkeypatch|\bpatch\(|@patch")


def mock_lines(path=REPRO):
    """Lines of the repro that mock or patch code: such a repro tests the mock, not the package (smoke 2026-11-22:
    fastapi_11355 asserted isinstance(result, MockParamDetails), which no fix can make true)."""
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return []
    return [l.strip() for l in lines if MOCK_RE.search(l) and not l.strip().startswith("#")]


def main():
    os.chdir(WS)
    reverted = revert_source_edits()
    if reverted:
        print("UNDONE: %s had been changed; nothing may change the code before the executor." % ", ".join(reverted[:5]))
    print("=== REPRO (%s on a clean copy of the original code, with call tracing)" % REPRO)
    if not os.path.isfile(REPRO):
        print("RESULT: NOT WRITTEN (no %s yet%s)" % (REPRO, "" if os.path.isfile(TODO) else ", and no %s" % TODO))
        print("VERDICT: NO REPRO YET.")
        print("NEXT: one response with two run_command tool calls (real calls, never a ```bash block or text): "
              "cat > %s <<'EOF' ... EOF with the repro, and cat > %s <<'EOF' ... EOF with the todo items. Then run "
              "python3 /tmp/trace.py again." % (REPRO, TODO))
        return
    rc, _, err = sh("python3 -c 'import sys; compile(open(sys.argv[1]).read(), sys.argv[1], \"exec\")' %s" % REPRO, timeout=20)
    if rc != 0:
        print("RESULT: BROKEN (the script does not compile)\n%s" % tail(err, 3))
        print("VERDICT: THE SCRIPT DOES NOT COMPILE.")
        print("NEXT: write the whole corrected script with cat > %s <<'EOF' and run python3 /tmp/trace.py again." % REPRO)
        return
    e = fresh_base()
    if e:
        print("RESULT: ERROR (no clean copy: %s)\nVERDICT: NONE (trace.py could not run)\nNEXT: give your answer "
              "without the repro." % e)
        return
    try:
        res = run(BASE)
    finally:
        sh("git checkout -q -f HEAD -- . && git clean -fdq", cwd=BASE)
    v = classify(res)
    targets = read_targets()
    rows = reach(res, targets)
    exc = res.get("exc") or {}
    eline = error_line(res["out"]) or ("exit %d" % res["rc"])
    where = ""
    if exc:
        where = " (raised in %s line %s%s)" % ("your script" if exc.get("where") == "repro" else exc.get("file") or "a library",
                                               exc.get("line"), (" in `%s`" % exc.get("func")) if exc.get("where") == "package" else "")
    label = {"passes": "NOT REPRODUCED: it passes (exit 0) on the original code",
             "timeout": "TIMED OUT after %ss" % REPRO_TIMEOUT,
             "broken": "BROKEN: " + eline,
             "self-error": "SELF-ERROR: %s%s: a mistake in the script itself, not the issue" % (eline, where),
             "missing-name": "MISSING NAME: %s%s" % (eline, where),
             "env-error": "ENVIRONMENT ERROR: %s%s: a missing dependency, not the issue" % (eline, where),
             "reproduced": "REPRODUCED: it fails on the original code with %s%s" % (eline, where)}[v]
    print("RESULT: " + label)
    if exc.get("where") == "repro" and exc.get("src"):
        print("  at your line %s: %s" % (exc.get("line"), exc.get("src").strip()[:160]))
    out = res["out"]
    if out:
        print("OUTPUT (last lines):\n" + tail(out, 8))
    print("=== REACH (did the script run the code your todo list changes?)")
    if not os.path.isfile(TODO):
        print("%s does not exist: write it now with cat > %s <<'EOF' (the executor's check reads it)" % (TODO, TODO))
    elif not targets:
        print("no `FILE` `NAME` items in %s (put the file path and the name in backticks)" % TODO)
    for item, f, status in rows:
        print("- `%s` %s: %s" % (f, " ".join("`%s`" % n for n in re.findall(r"`([^`]+)`", item)[1:2]), status))
    ran = ran_summary(res, targets)
    print("Repository code that ran: " + ("; ".join(ran) if ran else "none (the script never called the package's code)"))
    ok_reach = reached(rows) or (not targets and bool(res["calls"]))
    only_new = bool(rows) and all(r[2].startswith("NEW") for r in rows)
    mocks = mock_lines()
    if v == "reproduced" and mocks:
        print("VERDICT: THE SCRIPT MOCKS OR PATCHES CODE: %s" % mocks[0][:120])
        print("NEXT: a mock tests itself, not the package. Import and call the package's real classes and functions "
              "the way the issue or a related test does. Write the whole script again and run python3 /tmp/trace.py.")
    elif v == "reproduced" and (ok_reach or only_new):
        print("VERDICT: REPRO OK: it runs the code the fix changes and fails the way the issue describes (check that "
              "the error above is the one the issue means).")
        print("NEXT: give your answer, with the DIAGNOSIS from what the output shows.")
    elif v == "reproduced":
        print("VERDICT: FAILS, BUT NEVER RUNS THE TODO CODE.")
        print("NEXT: either the todo list points at the wrong place (see the repository code that ran: is the cause "
              "there?) or the script fails before it gets there. Fix whichever is wrong, then run python3 /tmp/trace.py again.")
    elif v == "passes" and ok_reach:
        print("VERDICT: RUNS THE CODE BUT CHECKS NOTHING THAT IS WRONG.")
        print("NEXT: print what that code returns (print('OBSERVED:', repr(value))) and assert the exact value, name, "
              "message or exception the issue asks for. Write the whole script again and run python3 /tmp/trace.py.")
    elif v == "passes":
        print("VERDICT: NEVER RUNS THE TODO CODE AND PASSES.")
        print("NEXT: call the package the way the issue (or a related test file) does, so the code in the todo list "
              "runs; print what it returns and assert what the issue expects. Write the whole script again.")
    elif v == "self-error":
        print("VERDICT: THE SCRIPT ITSELF IS WRONG.")
        print("NEXT: fix that line of the script (a wrong call, attribute or argument; a property is not called with "
              "()), using the code the locator printed. Write the whole script again and run python3 /tmp/trace.py.")
    elif v == "missing-name":
        print("VERDICT: THE SCRIPT IMPORTS A NAME THAT DOES NOT EXIST.")
        print("NEXT: if the issue asks to add exactly that name, keep the import but also call it; otherwise import "
              "it from where it is defined (git grep -n 'def NAME\\|class NAME'). Write the whole script again.")
    else:
        print("VERDICT: THE SCRIPT DOES NOT SHOW THE ISSUE (%s)." % v)
        print("NEXT: fix the script (small inputs, no network, no waiting) and run python3 /tmp/trace.py again.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("RESULT: ERROR (%s: %s)" % (type(exc).__name__, str(exc)[:160]))
        print("VERDICT: NONE (trace.py could not run)")
        print("NEXT: give your answer without the repro.")
