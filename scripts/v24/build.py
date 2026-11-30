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
DST = P / "submissions" / (sys.argv[1] if len(sys.argv) > 1 else "v24_e4b")
HERE = Path(__file__).resolve().parent


def sub(text, old, new, count=1):
    assert text.count(old) == count, "%d x %r" % (text.count(old), old[:90])
    return text.replace(old, new)


# ------------------------------------------------------------------------------------------------ swe.py
swe = (SRC / "skills/tools/scripts/scripts/swe.py").read_text()
swe = sub(swe, 'import ast\nimport collections\nimport json\n', 'import ast\nimport collections\nimport hashlib\nimport io\nimport json\n')
swe = sub(swe, 'WS = "/workspace"\nSTATE = "/tmp/swe"\n', (HERE / "swe_head.py").read_text())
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
swe = sub(swe, "def main():\n    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:", "def run_main():\n    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:")
swe = sub(swe, '\n\nif __name__ == "__main__":\n', "\n\n" + (HERE / "swe_tail.py").read_text() + '\n\nif __name__ == "__main__":\n')
swe = sub(swe, '"""v16 agent-computer interface:', '"""v24 (two attempts in /workspace/w1 and /workspace/w2, then pick/choose: see the end of this file). Based on the\nv16 agent-computer interface:')

# ------------------------------------------------------------------------------------------------ setup.py
setup = (SRC / "skills/tools/scripts/scripts/setup.py").read_text()
setup = sub(setup, 'import importlib.util\nimport json\n', 'import fcntl\nimport importlib.util\nimport json\n')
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
                f.write("\\n/w1/\\n/w2/\\n")
    except OSError:
        pass


def make_copy():
    """This attempt's own full copy of the repository (with its .git), made once from the unchanged /workspace."""
    if os.path.isdir(os.path.join(COPY, ".git")):
        return True
    if TREE != "w1":                    # a very large repository gets one attempt only (the local ones: 37-250 MB)
        try:
            mb = int(subprocess.run("du -sm --exclude=./w1 --exclude=./w2 .", shell=True, cwd=WS, capture_output=True,
                                    text=True, timeout=60).stdout.split()[0])
        except (ValueError, IndexError, OSError, subprocess.TimeoutExpired):
            mb = 0
        if mb > BIG_MB:
            return False
    os.makedirs(COPY, exist_ok=True)
    try:
        r = subprocess.run("tar -C %s --exclude=./w1 --exclude=./w2 -cf - . | tar -C %s -xf -" % (WS, COPY), shell=True,
                           capture_output=True, timeout=150)
        ok = r.returncode in (0, 1)        # 1: tar's "file changed as we read it" warning, the copy is made
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not os.path.isdir(os.path.join(COPY, ".git")):     # no tar: copy with Python
        shutil.rmtree(COPY, ignore_errors=True)
        try:
            shutil.copytree(WS, COPY, symlinks=True, ignore=lambda d, names: [n for n in names if d == WS and n in ("w1", "w2")])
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
setup = sub(setup, '"""v20 setup (v19 + a later run', '"""v24 setup for one of two attempts (TREE below; built by scripts/v24/build.py): makes this attempt\'s copy of the\nrepository in /workspace/<TREE> and tells the agent to work there. Based on the v20 setup (v19 + a later run')

# ------------------------------------------------------------------------------------------------ write
if DST.exists():
    shutil.rmtree(DST)
(DST / "sub_agents").mkdir(parents=True)
shutil.copy(SRC / "eval_config.yaml", DST / "eval_config.yaml")
shutil.copy(SRC / "sampling.yaml", DST / "sub_agents/sampling.yaml")
(DST / "sub_agents/picker_sampling.yaml").write_text((HERE / "picker_sampling.yaml").read_text())
skill_md = (SRC / "skills/tools/scripts/SKILL.md").read_text()
for n in ("1", "2"):
    tree = "w" + n
    d = DST / "skills" / ("t" + n) / "scripts"
    (d / "scripts").mkdir(parents=True)
    (d / "SKILL.md").write_text(skill_md)
    (d / "scripts/setup.py").write_text(setup.replace("@TREE@", tree))
    (d / "scripts/swe.py").write_text(swe)
    (DST / "sub_agents" / ("attempt_%s.md" % n)).write_text((HERE / "attempt.md").read_text().replace("@TREE@", tree))
    (DST / "sub_agents" / ("attempt_%s.yaml" % n)).write_text((HERE / "attempt.yaml").read_text().replace("@N@", n))
d = DST / "skills/pick/scripts"
(d / "scripts").mkdir(parents=True)
(d / "SKILL.md").write_text((HERE / "pick_SKILL.md").read_text())
(d / "scripts/pick.py").write_text((HERE / "pick.py").read_text())
(d / "scripts/swe.py").write_text(swe)
for name in ("attempts.yaml", "picker.yaml", "picker.md"):
    (DST / "sub_agents" / name).write_text((HERE / name).read_text())
(DST / "agent.yaml").write_text((HERE / "agent.yaml").read_text())
for f in sorted(DST.rglob("*")):
    if f.is_file():
        print("%7d %s" % (f.stat().st_size, f.relative_to(DST)))
for f in DST.rglob("*.py"):
    compile(f.read_text(), str(f), "exec")          # syntax only, writes no .pyc
print("built", DST)
