"""PROBE_CHECK template for the signal bench (docs/signal_plan.md). make_check.py fills @@SWE_B64@@ with a
submission's swe.py and writes the runnable check; run_folders.py --mode probe runs it inside the agent container
with /workspace = original code (HEAD) + the patch under test (gold or an agent's) in the working tree.

Signals, all computed the way the agent could at test time (no gold, no hidden tests):
  S0  the `tests` helper's own output (related existing tests, failures rerun on the original code) -> verdict
  S1  do those same test files execute the changed lines? (sys.monitoring / settrace on the changed files only)
Prints one line 'SIGNAL {json}'.
"""
import ast
import base64
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time

SWE_B64 = "@@SWE_B64@@"
WS = "/workspace"
T0 = time.time()
os.chdir(WS)

# ------------------------------------------------------------------ the submission's own helpers
os.makedirs("/tmp/swe", exist_ok=True)
open("/tmp/_swe_mod.py", "w").write(base64.b64decode(SWE_B64).decode())
sys.path.insert(0, "/tmp")
import _swe_mod as swe  # noqa: E402

srcs = [p for st, p in swe.changed_files() if p.endswith(".py") and not swe.is_test(p)]
res = {"srcs": srcs}

buf = io.StringIO()
t = time.time()
with contextlib.redirect_stdout(buf):
    try:
        swe.cmd_tests([])
    except Exception as e:  # noqa: BLE001
        print("CRASH %s: %s" % (type(e).__name__, e))
s0 = buf.getvalue()
res["s0_secs"] = round(time.time() - t, 1)
res["s0_out"] = s0[:2500] + ("\n...\n" + s0[-800:] if len(s0) > 3300 else s0[2500:])


def s0_verdict(o):
    if "CRASH" in o:
        return "crash"
    if "No changed source files" in o:
        return "no_src_change"
    if "Found no existing test file" in o:
        return "no_related_tests"
    if "timed out" in o:
        return "timeout"
    if "could not run" in o:
        return "could_not_run"
    if "NEW FAILURES" in o:
        return "new_fail"
    if o.startswith("PASSED") or "\nPASSED" in o or "PASSED:" in o:
        return "pass"
    if "Already failing" in o or "No new failures" in o:
        return "old_fail_only"
    if "Result:" in o:
        return "fail_unclassified"
    return "other"


res["s0"] = s0_verdict(s0)
m = re.search(r"Test files for [^:]*: (.*)", s0)
targets = m.group(1).split() if m else (swe.pick_tests(srcs) if srcs else [])
res["targets"] = targets


# ------------------------------------------------------------------ S1: changed lines -> statement spans
def changed_new_lines(path):
    """New-side line numbers the working-tree diff touches in path (all lines for an untracked file);
    a deletion-only hunk contributes the lines on both sides of the gap."""
    code, out = swe.sh(["git", "diff", "-U0", "--no-color", "HEAD", "--", path])
    if not out.strip():
        try:
            return set(range(1, len(swe.read_lines(path)) + 1))
        except OSError:
            return set()
    lines = set()
    for mm in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", out, re.M):
        start, n = int(mm.group(1)), int(mm.group(2) if mm.group(2) is not None else 1)
        if n == 0:
            lines.update({max(start, 1), start + 1})
        else:
            lines.update(range(start, start + n))
    return lines


def spans(path, lines):
    """For the changed lines: the spans of the innermost statements containing them (line events fire on the
    statement's lines) and of the innermost enclosing def (None = module level)."""
    try:
        tree = ast.parse(open(os.path.join(WS, path), encoding="utf8", errors="replace").read())
    except (SyntaxError, ValueError, OSError):
        return [], []
    stmts, defs = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt) and hasattr(node, "end_lineno"):
            stmts.append((node.lineno, node.end_lineno))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defs.append((node.lineno, node.end_lineno))
    s_out, d_out = set(), set()
    for ln in lines:
        inner = [s for s in stmts if s[0] <= ln <= s[1]]
        if inner:
            s_out.add(min(inner, key=lambda s: s[1] - s[0]))
        dd = [d for d in defs if d[0] <= ln <= d[1]]
        if dd:
            d_out.add(min(dd, key=lambda d: d[1] - d[0]))
    return sorted(s_out), sorted(d_out)


PLUGIN = r'''
import json, os, sys, threading
_T = set(json.loads(os.environ["REACH_FILES"]))
_HIT = {}
def _rec(f, ln):
    _HIT.setdefault(f, set()).add(ln)
if hasattr(sys, "monitoring"):
    M = sys.monitoring; E = M.events; TOOL = 3
    try:
        M.use_tool_id(TOOL, "reach")
    except ValueError:
        TOOL = 4; M.use_tool_id(TOOL, "reach")
    def _start(code, off):
        if code.co_filename in _T:
            M.set_local_events(TOOL, code, E.LINE)
        return M.DISABLE
    def _line(code, ln):
        _rec(code.co_filename, ln)
        return M.DISABLE
    M.register_callback(TOOL, E.PY_START, _start)
    M.register_callback(TOOL, E.LINE, _line)
    M.set_events(TOOL, E.PY_START)
else:
    def _local(frame, ev, arg):
        if ev == "line":
            _rec(frame.f_code.co_filename, frame.f_lineno)
        return _local
    def _glob(frame, ev, arg):
        if frame.f_code.co_filename in _T:
            _rec(frame.f_code.co_filename, frame.f_lineno)
            return _local
        return None
    sys.settrace(_glob); threading.settrace(_glob)
def _dump():
    with open(os.environ["REACH_OUT"], "w") as fh:
        json.dump({k: sorted(v) for k, v in _HIT.items()}, fh)
def pytest_unconfigure(config):
    _dump()
'''

reach = {"reach_secs": 0.0}
if srcs and targets:
    ch = {p: changed_new_lines(p) for p in srcs}
    sp = {p: spans(p, ch[p]) for p in srcs}
    os.makedirs("/tmp/_reach", exist_ok=True)
    open("/tmp/_reach/_reach_plugin.py", "w").write(PLUGIN)
    absf = {os.path.join(WS, p): p for p in srcs}
    env = dict(swe.PYTEST_ENV, REACH_FILES=json.dumps(sorted(absf)), REACH_OUT="/tmp/_reach/out.json",
               PYTHONPATH="/tmp/_reach" + (":" + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else ""))
    budget = max(20, min(100, int(225 - (time.time() - T0))))
    cmd = ["python3", "-s", "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", "--import-mode=prepend",
           "-p", "_reach_plugin"] + (["--timeout=10"] if swe.has_timeout_plugin() else []) + targets
    t = time.time()
    try:
        os.remove("/tmp/_reach/out.json")
    except OSError:
        pass
    rc, out = swe.sh(cmd, cwd=WS, timeout=budget, env=env)
    reach["reach_secs"] = round(time.time() - t, 1)
    reach["reach_rc"] = rc
    reach["reach_summary"] = swe.summary_line(out)
    try:
        hit = json.load(open("/tmp/_reach/out.json"))
    except (OSError, ValueError):
        hit = None
    if hit is None:
        reach["reach"] = "no_data"
    else:
        line_hit = fn_hit = file_hit = False
        for a, p in absf.items():
            h = set(hit.get(a, []))
            file_hit |= bool(h)
            stm, dfs = sp[p]
            line_hit |= any(any(s <= x <= e for x in h) for s, e in stm)
            fn_hit |= any(any(s <= x <= e for x in h) for s, e in dfs)
            if not dfs:   # module-level change only
                fn_hit |= line_hit
        reach["reach"] = "line" if line_hit else "function" if fn_hit else "file" if file_hit else "none"
        reach["n_changed"] = sum(len(v) for v in ch.values())
res.update(reach)
res["total_secs"] = round(time.time() - T0, 1)
print("SIGNAL " + json.dumps(res))
