#!/usr/bin/env python3
"""Builds submissions/v24_e4b from submissions/v23_e4b: two attempts at once, then one patch is chosen.

Why (2026-11-25): on valid112 one run solves ~16 of the ~34 tasks the model ever solves; a second independent attempt
is right on many of the misses, and a picker is right in ~77% of the pairs where exactly one attempt is right (when
only one attempt finished before its time: that one, 100% offline; otherwise E4B comparing the two diffs: 67-70%).
The server keeps its speed with twice the streams (83 -> 81 tokens/s per stream at 4 -> 8 streams).

Layout: SequentialAgent[ ParallelAgent[attempt_1, attempt_2], picker ].
- attempt_N works in its own full copy of the repository, /workspace/wN (edit_file only reaches /workspace, so the
  copies live inside it; /workspace/.git/info/exclude hides them). Every command is `cd wN && ...`, file paths in
  every helper output carry the wN/ prefix (edit_file needs it). No submit tool: an attempt ends with the reply DONE
  (a submit followed by a text reply would end the whole session and cut the other attempt).
- swe.py keeps /workspace itself holding the patch of the attempt that is furthest along, so the harness's fallback
  diff is one attempt's patch if the time runs out before the picker.
- picker: runs scripts/pick.py; one patch, equal patches, or exactly one finished attempt -> that patch is put in
  place; otherwise both diffs are shown and it runs `choose 1|2`; then submit_patch.

usage: scripts/v24/build.py [dest name, default v24_e4b]
"""
import shutil
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
SRC = P / "submissions/v23_e4b"
DST = P / "submissions" / (sys.argv[1] if len(sys.argv) > 1 else "v25_e4b")
N = int(sys.argv[2]) if len(sys.argv) > 2 else 3
NAMES = ["w%d" % i for i in range(1, N + 1)]
CALLS = {2: 40, 3: 28}.get(N, 22)
GRACE = int(sys.argv[4]) if len(sys.argv) > 4 else 0       # seconds an attempt may go on after another one finished cleanly
STAGES = int(sys.argv[3]) if len(sys.argv) > 3 else 1      # agents in a row per attempt: a text reply that is not the end
# of the work ends one agent, and the next one goes on from the setup summary (there is no nudge inside a ParallelAgent)
HERE = Path(__file__).resolve().parent
# time=<minutes>: the session limit (eval_config.yaml) and with it an attempt's time (the session minus 90 s for the picker).
# Without it: 8 minutes and 360 s per attempt, as in v24-v24f.
MINUTES = next((int(a[5:]) for a in sys.argv[5:] if a.startswith("time=")), 0)
SECS = MINUTES * 60 - 90 if MINUTES else 360
LABEL = ("%dm" % (SECS // 60)) + ("%02ds" % (SECS % 60) if SECS % 60 else "")
WORDS = ("%d minutes" % (SECS // 60)) + (" %d seconds" % (SECS % 60) if SECS % 60 else "")
SKIPSLOW = "skipslow" in sys.argv[5:]
SELFSUBMIT = "selfsubmit" in sys.argv[5:]              # v24j: an attempt calls submit_patch itself after its review; the first submit ends the task
SPLIT = "split" in sys.argv[5:]                        # v26: each attempt is a locate agent (no edit tool, ends with FILE / LINES / FIX) and then a fix agent with a clean history
VIEWMAX = next((int(a[5:]) for a in sys.argv[5:] if a.startswith("view=")), 0)   # v24q: lines per view (100 as in SWE-agent's viewer when not given)
SEARCHFUNCS = "searchfuncs" in sys.argv[5:]            # v24p: per file, the other functions that hold matches (with their line ranges)
SEARCHPLUS = "searchplus" in sys.argv[5:]              # v24n: search also lists the files ranked 6-20, definitions outside the five shown and names found nowhere
CLEANSUBMIT = "cleansubmit" in sys.argv[5:]            # v24m: the helper mentions submit_patch to an attempt only after a review without flags; otherwise the attempt ends with DONE and the picker decides
SUBMITGUARD = "submitguard" in sys.argv[5:]            # v24j6b: an attempt without a change is not told to submit (its empty submit would end the task)
LINEFIX = "linefix" in sys.argv[5:]                    # v24k: a second view of the same lines of an unchanged file shows line numbers and offers `setlines`
FULLHIST = "fullhistory" in sys.argv[5:]              # v27: attempts keep the default history setting instead of include_contents none (same prompt without compaction; with Kaggle's compaction the "current turn" lookup of include_contents none crashes the session, scripts/v27/compaction_repro.py)
DEMO = "demo" in sys.argv[5:]                          # v28: a six-line worked example of a whole task in the attempt prompt (SWE-agent's demonstration, in prose: no tool syntax)
ANYTESTS = "anytests" in sys.argv[5:]                  # v29: setup's suite step also finds a tests folder inside the package (pkg/tests, src/pkg/tests, pkg/_tests)
LIBPATHS = "libpaths" in sys.argv[5:]                  # v29: test and repro runs in an attempt copy also import packages that live in another top-level folder (lib/pkg, python/pkg) from that copy
ANYBOX = "anysandbox" in sys.argv[5:]                  # v24h: the scripts find the sandbox folders themselves (Docker or subprocess sandbox)                      # v24f: later test runs leave out the tests known to be slow


def sub(text, old, new, count=1):
    assert text.count(old) == count, "%d x %r" % (text.count(old), old[:90])
    return text.replace(old, new)


# ------------------------------------------------------------------------------------------------ swe.py
swe = (SRC / "skills/tools/scripts/scripts/swe.py").read_text()
swe = sub(swe, 'import ast\nimport collections\nimport json\n', 'import ast\nimport collections\nimport hashlib\nimport io\nimport json\n')
swe = sub(swe, 'WS = "/workspace"\nSTATE = "/tmp/swe"\n', (HERE / "swe_head.py").read_text().replace("@TREES@", repr(tuple(NAMES))).replace("@CALLS@", str(CALLS)).replace("@GRACE@", str(GRACE)).replace("@SELFSUBMIT@", str(SELFSUBMIT)).replace("@SPLIT@", str(SPLIT)).replace("@SECS@", str(SECS)).replace("@LABEL@", LABEL).replace("@SESSION@", str((MINUTES or 8) * 60)))
swe = sub(swe, '''def rel(path):
    p = path.strip()
    if p.startswith(WS + "/"):
        p = p[len(WS) + 1:]
    while p.startswith("./"):
        p = p[2:]
    return p
''', '''def rel(path):
    p = path.strip()
    for lead in [ROOT + "/" + t + "/" for t in TREES] + [ROOT + "/"]:
        if p.startswith(lead):
            p = p[len(lead):]
            break
    while p.startswith("./"):
        p = p[2:]
    for t in TREES:                        # v24: paths are shown with the attempt's folder in front
        if p.startswith(t + "/"):
            p = p[len(t) + 1:]
    return p
''')
swe = sub(swe, '''        start = float(open(os.path.join(STATE, "start")).read())
    except (OSError, ValueError):
        return None
    return 8 * 60 - (time.time() - start)''', '''        start = float(open(os.path.join(SHARED, "start")).read())
    except (OSError, ValueError):
        return None
    return BUDGET - (time.time() - start)''')
swe = sub(swe, "used = 0 if left is None else 8 * 60 - left", "used = 0 if left is None else BUDGET - left")
swe = sub(swe, "    used = 8 * 60 - left\n", "    used = BUDGET - left\n")
swe = sub(swe, '"=== Where this task stands (%dm%02ds of 8m used). Your history was cleared; this is what you did so far:"\n          % (used // 60, used % 60))',
          '"=== Where this task stands (%dm%02ds of %s used). Your history was cleared; this is what you did so far:"\n          % (used // 60, used % 60, BUDGET_LABEL))')
swe = sub(swe, 'print("[%dm%02ds of 8m used; %s]" % (used // 60, used % 60, hint))',
          'print("[%dm%02ds of %s used; %s]" % (used // 60, used % 60, BUDGET_LABEL, hint))')
swe = sub(swe, 'hint = "next: tests"', 'hint = "next: run_command with command tests"')
swe = sub(swe, 'REPRO = "/tmp/repro.py"', 'REPRO = "/tmp/repro_%s.py" % TREE if TREE else "/tmp/repro.py"')
swe = sub(swe, '    print("\\n".join(lines[start - 1:end]))\n', '    print(RAW0 + "\\n".join(lines[start - 1:end]) + RAW1)\n')
# a finished attempt stops looking: after a review without flags the commands answer "reply DONE"
swe = sub(swe, '''        hint = "next: fix the FLAG lines above, then call submit_patch" if flags else "next: call submit_patch now"
''', '''        hint = "next: fix the FLAG lines above, then call submit_patch" if flags else "next: call submit_patch now"
        if TREE and not flags:
            try:
                open(os.path.join(STATE, "submit_mode"), "w").close()
            except OSError:
                pass
''')
swe = sub(swe, '''    s = restart_state()
    if s.get("pending"):
        if s.get("refusals", 0) < 2:''', '''    if TREE:                                # v24: an attempt has no restarts; its time and its calls end it
        left = time_left()
        # v24e: once another attempt has finished cleanly (review without flags), this one gets GRACE more seconds.
        # On 330 two-attempt tasks: mean session -42 s at 90 s grace, and none of the 91 resolved tasks had its
        # submitted patch come from an attempt still working at that point.
        if GRACE:
            done_at = [os.path.getmtime(f) for f in (os.path.join("/tmp/swe_" + t, "submit_mode") for t in TREES if t != TREE)
                       if os.path.exists(f)]
            if done_at and time.time() > min(done_at) + GRACE and not os.path.exists(os.path.join(STATE, "submit_mode")):
                try:
                    open(os.path.join(STATE, "timeup"), "w").close()
                except OSError:
                    pass
                print(OTHER_DONE)
                return True
        if left is not None and left < TWIN_STOP:
            try:
                open(os.path.join(STATE, "timeup"), "w").close()
            except OSError:
                pass
            print(TIME_UP)
            return True
        try:
            n_calls = sum(1 for _ in open(CALLS))
        except OSError:
            n_calls = 0
        if n_calls >= TWIN_CALLS:
            print(CALLS_UP)
            return True
        return False
    s = restart_state()
    if s.get("pending"):
        if s.get("refusals", 0) < 2:''')
swe = sub(swe, '''    brief = "--brief" in args
    left = time_left()
    used = 0 if left is None else BUDGET - left''', '''    brief = "--brief" in args
    if attempt_over():                      # nothing to go on with: a summary would only invite more calls
        print(COMPLETE)
        return
    left = time_left()
    used = 0 if left is None else BUDGET - left''')
swe = sub(swe, "def main():\n    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:", "def run_main():\n    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:")
swe = sub(swe, '\n\nif __name__ == "__main__":\n', "\n\n" + (HERE / "swe_tail.py").read_text() + '\n\nif __name__ == "__main__":\n')
if LIBPATHS:
    swe = sub(swe, 'def repro_paths(copy):\n    return ([os.path.join(copy, "src")] if os.path.isdir(os.path.join(copy, "src")) else []) + [copy]\n',
              (HERE / "swe_libpaths.py").read_text())
if SKIPSLOW:
    # v24f. A few tests make a suite slow (requests: 4 tests are 36 of 39 s; httpx: 22 tests with a 3 s teardown are 66 s),
    # and every tool call of the whole run waits while one runs. Tests that took SLOW_SECS or more in an earlier run
    # (setup's suite run or a tests/pytest call of any attempt) are left out of later runs unless asked for by id, and a
    # run that reaches its time cap is stopped with SIGINT so it still reports what it did.
    swe = sub(swe, 'def run_pytest(targets, cwd, timeout):\n', (HERE / "swe_slow.py").read_text() + '\n\ndef run_pytest_old(targets, cwd, timeout):\n')
    swe = sub(swe, "    code, out = sh(cmd + args, cwd=WS, timeout=budget, env=PYTEST_ENV)\n", "    code, out = timed_pytest(cmd, args, WS, budget)\n")
    swe = sub(swe, '''    summ = summary_line(out)
    if code == 124:
        print("Tests timed out after %d s. Run a single test file or test id instead." % budget)
        return
    failed = parse_failed(out)
    if code == 0:''', '''    summ = summary_line(out)
    slow = set(slow_ids())                       # a failure that took over SLOW_SECS is a test that times out here
    timed = [f for f in parse_failed(out) if f in slow]
    failed = [f for f in parse_failed(out) if f not in slow]
    if code == 124:
        if not summ:
            print("Tests timed out after %d s. Run a single test file or test id instead." % budget)
            return
        print("Stopped after %d s (the rest of these tests is slow). Up to there: %s" % (budget, summ))
        if not failed:
            return
    elif code == 0:''')
    # a run that printed no summary at all did not run (for example "No module named pytest"): say so, not "No new failures"
    swe = sub(swe, "    if code in (4, 5) or (not failed and code != 1):\n        tail = ", "    if code in (4, 5) or (not failed and code != 1) or (not summ and not failed and not timed):\n        tail = ")
    swe = sub(swe, '''    elif old:
        print("No new failures.")''', '''    else:
        print("No new failures." + (" (%d tests that time out in this sandbox are not counted.)" % len(timed) if timed else ""))''')
swe = sub(swe, '"""v16 agent-computer interface:', '"""v24 (two attempts in /workspace/w1 and /workspace/w2, then pick/choose: see the end of this file). Based on the\nv16 agent-computer interface:')

if LINEFIX:
    # 20% of attempts view the same lines again after two or more failed edit_file calls, and two thirds of them never
    # land another edit (4 full runs, 2026-11-27): the old text was changed by their own earlier edit (35% of failed
    # edits), matches several places (18%) or differs in spacing. Replayed on 20 such views x 3: with the hint the next
    # call is `setlines` in 40% (as it was: edit_file again in 82%). The command is v16's line edit (cmd_edit: replaces
    # the lines, refuses a result that does not parse).
    LF_FUNC, LF_VIEW = (HERE / "swe_linefix.py").read_text().split("#---- view block\n")
    swe = sub(swe, 'VIEW_NOTE = ""', 'LINE_NOTE = ""      # set by view when it offers setlines (v24k)\nVIEW_NOTE = ""')
    swe = sub(swe, '    print("%s lines %d-%d of %d (exact file text below, no line numbers):" % (path, start, end, n))\n'
                   '    print(RAW0 + "\\n".join(lines[start - 1:end]) + RAW1)\n', LF_VIEW)
    swe = sub(swe, 'def cmd_view(args):\n', LF_FUNC.rstrip("\n") + '\n\n\ndef cmd_view(args):\n')
    swe = sub(swe, '    if VIEW_NOTE:\n        hint = hint + "; " + VIEW_NOTE\n',
              '    if VIEW_NOTE:\n        hint = hint + "; " + VIEW_NOTE\n    if LINE_NOTE and left >= 90:\n        hint = LINE_NOTE\n')
    swe = sub(swe, 'COMMANDS = {"search": cmd_search, "view": cmd_view, "edit": cmd_edit,', 'COMMANDS = {"search": cmd_search, "view": cmd_view, "edit": cmd_edit, "setlines": cmd_edit,')
    assert swe.count("    print(numbered(out[lo - 1:hi], lo))\n") == 2
    swe = swe.replace("    print(numbered(out[lo - 1:hi], lo))\n", "    print(RAW0 + numbered(out[lo - 1:hi], lo) + RAW1)\n")
    swe = sub(swe, "edit %s %d %d <<'EOF', then the lines, then EOF on its own line. ", "setlines %s %d %d <<'EOF', then the lines, then EOF on its own line. ")

if SUBMITGUARD:
    # 5 v24j6 runs: 22 of 645 tasks ended with an empty patch submitted; in about 5 the other attempt was still working
    swe = sub(swe, '    if left < 90:\n        hint = "time is almost up: call submit_patch now"\n',
              '    if left < 90:\n        hint = "time is almost up: call submit_patch now" if (src_changed or not TREE) else "time is almost up: reply with the single word DONE now"\n')

if CLEANSUBMIT:
    # 8 self-submit runs: 6.6 tasks per run ended on a submit without a clean review that was not about time (after an
    # edit_file, or after tests with "next: ... review, then submit_patch"), 11% of them resolved; about 20 more per run
    # were submits at the end of the time. An attempt is now told to submit only after a clean review.
    swe = sub(swe, '    if left < 90:\n        hint = "time is almost up: call submit_patch now"\n',
              '    if left < 90:\n        hint = "time is almost up: call submit_patch now"\n'
              '        if TREE and not (src_changed and reviewed and os.path.exists(os.path.join(STATE, "submit_mode"))):\n'
              '            hint = "time is almost up: reply with the single word DONE now"\n')
    assert swe.count('        hint = "next: run_command with command review, then submit_patch"\n') == 2
    swe = swe.replace('        hint = "next: run_command with command review, then submit_patch"\n',
                      '        hint = "next: run_command with command review, then submit_patch" if not TREE else "next: run_command with command review"\n')
    swe = sub(swe, '    if left is not None and left < 90:\n        hint = "time is almost up: call submit_patch now"\n',
              '    if left is not None and left < 90:\n        hint = "time is almost up: call submit_patch now" if not TREE else "time is almost up: reply with the single word DONE now"\n')

if SEARCHPLUS:
    swe = sub(swe, "    best = [p for p in sorted(score, key=lambda p: -score[p]) if score[p] > 0][:5]\n",
              "    ranked = [p for p in sorted(score, key=lambda p: -score[p]) if score[p] > 0]\n    best = ranked[:5]\n")
    swe = sub(swe, '    print("\\nNext: view the most relevant function by its line range.")\n',
              (HERE / "swe_searchplus.py").read_text() + '    print("\\nNext: view the most relevant function by its line range.")\n')

if SEARCHFUNCS:
    swe = sub(swe, '        if len(hits) > 5:\n            print("  ... %d more matching lines" % (len(hits) - 5))\n', (HERE / "swe_searchfuncs.py").read_text())

if VIEWMAX:
    swe = sub(swe, "MAX_VIEW = 100", "MAX_VIEW = %d" % VIEWMAX)

PATHS = (HERE / "sandbox_paths.py").read_text()
if ANYBOX:
    swe = sub(swe, 'ROOT = "/workspace"\n', PATHS + '\n\nROOT, TMP = sandbox_paths()[:2]\n')
    swe = sub(swe, 'SHARED = "/tmp/swe" ', 'SHARED = TMP + "/swe" ')
    assert swe.count('"/tmp/swe_" + ') >= 8
    swe = swe.replace('"/tmp/swe_" + ', 'TMP + "/swe_" + ')
    swe = sub(swe, 'REPRO = "/tmp/repro_%s.py" % TREE if TREE else "/tmp/repro.py"', 'REPRO = TMP + ("/repro_%s.py" % TREE if TREE else "/repro.py")')

# ------------------------------------------------------------------------------------------------ setup.py
setup = (SRC / "skills/tools/scripts/scripts/setup.py").read_text()
setup = sub(setup, 'import importlib.util\nimport json\n', 'import fcntl\nimport importlib.util\nimport json\n')
if ANYTESTS:
    setup = sub(setup, '    roots = [d for d in ("tests", "test", "testing") if os.path.isdir(os.path.join(BASE, d))][:1]\n', '    roots = test_roots(BASE)\n')
    setup = sub(setup, 'def run_suite():\n', (HERE / "setup_anytests.py").read_text() + 'def run_suite():\n')
setup = sub(setup, 'WS = "/workspace"\nLIB = "/usr/local/lib/swe"\nSTATE = "/tmp/swe"\nBASE = os.path.join(STATE, "base")\n',
            'TREE = "@TREE@"                             # this attempt\'s copy of the repository: /workspace/@TREE@\n'
            'WS = "/workspace"\nLIB = "/usr/local/lib/swe"\nSTATE = "/tmp/swe"                         # shared: clock, suite result\n'
            'MINE = "/tmp/swe_" + TREE                   # this attempt\'s own state (swe.py uses the same folder)\n'
            'COPY = os.path.join(WS, TREE)\nBASE = os.path.join(STATE, "suite_base")\n')
setup = sub(setup, 'COMMANDS = ["search", "view", "tests", "review", "pytest", "grep", "repro"]',
            'COMMANDS = ["search", "view", "tests", "review", "pytest", "grep", "repro", "choose"]')
setup = sub(setup, '''NEXT = ("[next: if the issue contains a Python example, run it now with repro <<'EOF' ... EOF; if it has none, "
        "find the code]")''', '''NEXT = ("[next: if the issue contains a Python example, run it now: run_command with command cd %s && repro <<'EOF' "
        "... EOF; if it has none, find the code: run_command with command cd %s && search and 2-8 names from the "
        "issue]" % (TREE, TREE))
BIG_MB = 1200
COPIES = @COPIES@
EXCL = " ".join("--exclude=./" + t for t in COPIES)
WHERE = ("Your own copy of the repository is the folder %s. Start every command with `cd %s && `, for example "
         "cd %s && view %s/FILE 10 60. In edit_file, file paths start with %s/." % (TREE, TREE, TREE, TREE, TREE))''')
setup = sub(setup, '''    if not os.path.exists(SUITE_JSON):       # a later run prints its own first line (v20)
        print("Installed shell commands for run_command: search, view, tests, review.")
''', '''    open(os.path.join(STATE, "twins"), "w").close()          # swe.py: commands only run inside w1 or w2
    try:                                                      # git in /workspace must not see the copies
        ex = os.path.join(WS, ".git", "info", "exclude")
        have = open(ex).read() if os.path.exists(ex) else ""
        if "/w1/" not in have:
            os.makedirs(os.path.dirname(ex), exist_ok=True)
            with open(ex, "a") as f:
                f.write("\\n" + "".join("/%s/\\n" % t for t in COPIES))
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
''')
setup = sub(setup, '''    r = subprocess.run(["python3", "-I", "-B", os.path.join(LIB, "swe.py")] + list(args), capture_output=True,
                       text=True, timeout=60)''', '''    r = subprocess.run(["python3", "-I", "-B", os.path.join(LIB, "swe.py")] + list(args), capture_output=True,
                       text=True, timeout=60, cwd=COPY, env=dict(os.environ, SWE_TREE=TREE))''')
setup = sub(setup, '''    with open(os.path.join(STATE, "attempt"), "w") as f:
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
''', '''    os.makedirs(MINE, exist_ok=True)
    with open(os.path.join(MINE, "attempt"), "w") as f:
        f.write(str(time.time()))
    for name in ("seen",):
        try:
            os.remove(os.path.join(MINE, name))
        except OSError:
            pass
''')
setup = sub(setup, '''def main():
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
        print(swe("resume").rstrip("\\n"))
    mark_attempt()
''', '''def main():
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
        print(swe("resume").rstrip("\\n"))
    mark_attempt()
''')
setup = sub(setup, '''        print("All installed.")
        print(NEXT)
        try:
            mark_attempt()''', '''        print("All installed.")
        print(WHERE)
        print(NEXT)
        try:
            mark_attempt()''')
if SKIPSLOW:
    setup = sub(setup, 'cmd = ["timeout", str(SUITE_SECS), "python3", "-s", "-m", "pytest", roots[0], "-v", "-rfE", "--tb=no",',
                'cmd = ["timeout", "-s", "INT", "-k", "5", str(SUITE_SECS), "python3", "-s", "-m", "pytest", roots[0], "-v", "-rfE", "--tb=no", "--durations=60",')
setup = sub(setup, '"""v20 setup (v19 + a later run', '"""v24 setup for one of two attempts (TREE below; built by scripts/v24/build.py): makes this attempt\'s copy of the\nrepository in /workspace/<TREE> and tells the agent to work there. Based on the v20 setup (v19 + a later run')

if LINEFIX:
    setup = sub(setup, '"grep", "repro", "choose"]', '"grep", "repro", "choose", "setlines"]')
if SPLIT:
    setup = sub(setup, "        # a later run means the agent starts again with a clean history: say where the task stands\n",
                "        # a later run means the agent starts again with a clean history: say where the task stands\n"
                "        open(os.path.join(MINE, \"fixphase\"), \"w\").close()      # v26: from here on the fix agent works\n")
if ANYBOX:
    setup = sub(setup, 'WS = "/workspace"\nLIB = "/usr/local/lib/swe"\nSTATE = "/tmp/swe" ', PATHS + '\n\nWS, TMP, BIN, LIB = sandbox_paths()\nSTATE = TMP + "/swe" ')
    setup = sub(setup, 'MINE = "/tmp/swe_" + TREE', 'MINE = TMP + "/swe_" + TREE')
    setup = sub(setup, 'dest = os.path.join("/usr/local/bin", c)', 'dest = os.path.join(BIN, c)')
    setup = sub(setup, """f.write('#!/bin/sh\\nexec python3 -I -B %s/swe.py %s "$@"\\n' % (LIB, c))""", """f.write('#!/bin/sh\\nexec python3 -I -B "%s/swe.py" %s "$@"\\n' % (LIB, c))""")

def fix_prompt(text):
    """The attempt prompt for the agent that fixes after a locate agent: it starts from the note."""
    i, j = text.index("1. Reproduce, only when"), text.index("3. Diagnose:")
    text = text[:i] + ("1. Start from the note of the engineer who located the code (FILE, LINES, FIX: it comes with this task): view those lines and the function around them.\n"
                       "2. Check the note against the code. If there is no note or it is wrong, find the place yourself: search the names from the issue, then view only the functions you need.\n") + text[j:]
    text = sub(text, "If you ran the issue's example in step 1, run repro again (no arguments).", "If setup says the issue's example is saved, run repro again (no arguments).")
    return text


def self_submit_prompt(text):
    """The attempt prompt with v23's own finishing words: it submits itself."""
    text = sub(text, "using run_command (a shell) and edit_file.", "using run_command (a shell), edit_file and submit_patch.")
    text = sub(text, "6. Finish: run review once, fix its flags, then reply with the single word DONE. There is no submit tool: your patch is collected from %s when you reply DONE, so reply only when the work is finished." % text.split("folder ")[1].split(" ")[0],
               "6. Finish: run review once, fix its flags, then call submit_patch. The task only counts once submit_patch has answered: reply with one short sentence after that, never before.")
    if CLEANSUBMIT:
        text = sub(text, "reply with one short sentence after that, never before.", "reply with one short sentence after that, never before. If your time runs out before that, reply with the single word DONE: your changes are collected as they are.")
        return text
    return sub(text, "With less than a minute left, reply DONE.", "With less than a minute left, call submit_patch." if not SUBMITGUARD else
               "With less than a minute left, call submit_patch if you changed the code; if you changed nothing, reply with the single word DONE.")


# ------------------------------------------------------------------------------------------------ write
if DST.exists():
    shutil.rmtree(DST)
(DST / "sub_agents").mkdir(parents=True)
cfg = (SRC / "eval_config.yaml").read_text()
assert cfg.count("max_time_minutes: 8") == 1
(DST / "eval_config.yaml").write_text(cfg.replace("max_time_minutes: 8", "max_time_minutes: %d" % (MINUTES or 8)))
shutil.copy(SRC / "sampling.yaml", DST / "sub_agents/sampling.yaml")
(DST / "sub_agents/picker_sampling.yaml").write_text((HERE / "picker_sampling.yaml").read_text())
skill_md = (SRC / "skills/tools/scripts/SKILL.md").read_text()
for n in [str(i) for i in range(1, N + 1)]:
    tree = "w" + n
    d = DST / "skills" / ("t" + n) / "scripts"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text(skill_md)
    (d / "scripts/setup.py").write_text(setup.replace("@TREE@", tree).replace("@COPIES@", repr(tuple(NAMES))))
    (d / "scripts/swe.py").write_text(swe)
    (DST / "sub_agents" / ("attempt_%s.md" % n)).write_text((HERE / "attempt.md").read_text().replace("@TREE@", tree).replace("40 commands", "%d commands" % CALLS).replace("You have 6 minutes", "You have " + WORDS).replace("(at most 100)", "(at most %d)" % (VIEWMAX or 100))
        if not SELFSUBMIT else self_submit_prompt((HERE / "attempt.md").read_text().replace("@TREE@", tree).replace("40 commands", "%d commands" % CALLS).replace("You have 6 minutes", "You have " + WORDS)))
    if DEMO:
        md = DST / "sub_agents" / ("attempt_%s.md" % n)
        md.write_text(sub(md.read_text(), "If edit_file answers \"old_string not found\":", (HERE / "demo.md").read_text() + "If edit_file answers \"old_string not found\":"))
    base = (HERE / "attempt.yaml").read_text().replace("@N@", n)
    if SPLIT:
        fix_md = DST / "sub_agents" / ("attempt_%s.md" % n)
        fix_md.write_text(fix_prompt(fix_md.read_text()))
        (DST / "sub_agents" / ("locate_%s.md" % n)).write_text((HERE / "locate.md").read_text().replace("@TREE@", tree))
        loc = sub(base, "name: attempt_%s" % n, "name: locate_%s" % n)
        loc = sub(loc, "instruction: !include attempt_%s.md" % n, "instruction: !include locate_%s.md" % n)
        loc = sub(loc, "description: One of two attempts to fix the issue, in its own copy of the repository.", "description: Finds the code to change for one attempt and answers with FILE, LINES and FIX.")
        loc = sub(loc, "  - run_command\n  - edit_file\n", "  - run_command\n")
        (DST / "sub_agents" / ("locate_%s.yaml" % n)).write_text(loc)
        (DST / "sub_agents" / ("branch_%s.yaml" % n)).write_text(
            "# v26: one attempt = locate_%s (finds the place, no edit tool) then attempt_%s (fixes it, starting with a clean history,\n"
            "# the locate agent's three-line answer and setup's summary of what was viewed).\n"
            "name: branch_%s\nagent_class: SequentialAgent\ndescription: One attempt to fix the issue in its own copy of the repository.\nsub_agents:\n"
            "  - config_path: locate_%s.yaml\n  - config_path: attempt_%s.yaml\n" % (n, n, n, n, n))
    if SELFSUBMIT:
        base = sub(base, "  - run_command\n  - edit_file\n", "  - run_command\n  - edit_file\n  - submit_patch\n")
    if FULLHIST and not SPLIT and STAGES == 1:
        base = sub(base, "include_contents: none\n", "")
    (DST / "sub_agents" / ("attempt_%s.yaml" % n)).write_text(base)
    for s in "bcdef"[:STAGES - 1]:
        (DST / "sub_agents" / ("attempt_%s%s.yaml" % (n, s))).write_text(base.replace("name: attempt_%s\n" % n, "name: attempt_%s%s\n" % (n, s)))
    if STAGES > 1:
        (DST / "sub_agents" / ("branch_%s.yaml" % n)).write_text(
            "# One attempt as %d agents in a row with the same prompt, copy and skill. A text reply ends an agent (there is\n"
            "# no nudge inside a ParallelAgent); the next one starts with a clean history, runs setup.py, which prints where\n"
            "# the attempt stands, and goes on. When the work is finished it only replies DONE.\n"
            "name: branch_%s\nagent_class: SequentialAgent\ndescription: One attempt to fix the issue in its own copy of the repository.\nsub_agents:\n" % (STAGES, n)
            + "".join("  - config_path: attempt_%s%s.yaml\n" % (n, s) for s in [""] + list("bcdef"[:STAGES - 1])))
d = DST / "skills/pick/scripts"
(d / "scripts").mkdir(parents=True)
(d / "SKILL.md").write_text((HERE / "pick_SKILL.md").read_text())
pick = (HERE / "pick.py").read_text()
if ANYBOX:
    pick = sub(pick, 'LIB = "/usr/local/lib/swe"\n', PATHS + '\n\nWS, TMP, BIN, LIB = sandbox_paths()\n')
    pick = sub(pick, 'dest = "/usr/local/bin/choose"', 'dest = os.path.join(BIN, "choose")')
    pick = sub(pick, """f.write('#!/bin/sh\\nexec python3 -I -B %s/swe.py choose "$@"\\n' % LIB)""", """f.write('#!/bin/sh\\nexec python3 -I -B "%s/swe.py" choose "$@"\\n' % LIB)""")
    pick = sub(pick, 'timeout=120, cwd="/workspace")', 'timeout=120, cwd=WS)')
(d / "scripts/pick.py").write_text(pick)
(d / "scripts/swe.py").write_text(swe)
for name in ("picker.yaml", "picker.md"):
    (DST / "sub_agents" / name).write_text((HERE / name).read_text())
(DST / "sub_agents/attempts.yaml").write_text((HERE / "attempts.yaml").read_text().split("sub_agents:")[0] + "sub_agents:\n"
                                              + "".join("  - config_path: %s_%d.yaml\n" % ("branch" if (STAGES > 1 or SPLIT) else "attempt", i) for i in range(1, N + 1)))
(DST / "agent.yaml").write_text((HERE / "agent.yaml").read_text())
for f in sorted(DST.rglob("*")):
    if f.is_file():
        print("%7d %s" % (f.stat().st_size, f.relative_to(DST)))
for f in DST.rglob("*.py"):
    compile(f.read_text(), str(f), "exec")          # syntax only, writes no .pyc
print("built", DST)
