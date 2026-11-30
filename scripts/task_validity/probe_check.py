"""Measure how faithfully a submission's check script predicts the real grading (built 2026-11-19 for v12's
grader-replica check.py).

usage (one env folder at a time, like run_folders.py does; TMPDIR per folder):
  PROBE_PATCHES=gold|<dir with <task>.patch> PROBE_CHECK=<path to check.py> PROBE_OUT=<dir> \
  TMPDIR=<tmp> .venv/bin/python scripts/task_validity/probe_check.py eval --tasks local_env/envs/<f>/tasks.jsonl \
      --snapshots-dir competition_data/snapshots --submission-dir submissions/v12_e4b --results-dir <res> \
      --sandbox docker --image <image> --display quiet --task-ids ...

Inside the real agent container (after the harness has extracted the snapshot, installed the packages, written
pytest.ini and made the baseline commit), instead of running the agent it:
  1. applies the task's patch (gold, or <dir>/<task>.patch) to /workspace;
  2. puts the task's hidden test files at their paths under /tmp/issue_tests (check.py's ISSUE_DIR): the
     test_patch applied to a scratch checkout. ONLY for measuring the check; a submission never sees these tests;
  3. runs the check script and saves its output to PROBE_OUT/<task>.txt;
  4. returns an idle agent, so the harness ends the agent phase and grades the working tree (its fallback
     diff) for real.
Then compare PROBE_OUT/<task>.txt's CHECK RESULT with task_results.jsonl's resolved.
"""
import base64
import os
import re
import sys
from pathlib import Path

from google.adk.agents import BaseAgent
from swegemma import cli
from swegemma.harness import agent_runner

PATCHES = os.environ.get("PROBE_PATCHES", "gold")
# PROBE_HIDDEN=0: do not put the hidden tests under /tmp/issue_tests (measures the check as the agent sees it,
# e.g. the full-suite regression gate alone)
HIDDEN = os.environ.get("PROBE_HIDDEN", "1") != "0"
CHECK = Path(os.environ["PROBE_CHECK"]).read_text()
OUT = Path(os.environ["PROBE_OUT"])
OUT.mkdir(parents=True, exist_ok=True)


def hidden_new_test(test_patch: str) -> str:
    """Content of the .py test files the test_patch creates (sections with @@ -0,0), concatenated."""
    out = []
    for sec in re.split(r"(?m)^(?=--- a/)", test_patch):
        m = re.match(r"--- a/(\S+)", sec)
        if not m or not m.group(1).endswith(".py") or m.group(1).endswith("conftest.py"):
            continue
        if not re.search(r"(?m)^@@ -0,0 ", sec):
            continue
        body = sec.split("\n@@", 1)[1].split("\n", 1)[1]
        out.append("\n".join(l[1:] for l in body.splitlines() if l.startswith("+")))
    return "\n\n".join(out) + "\n"


def put(run, path, text):
    """Write text to path in the container in 24 KB pieces (one long command failed silently at ~120 KB, 2026-11-22)."""
    data = text.encode()
    r = run(f": > {path}")
    for i in range(0, max(len(data), 1), 24000):
        b64 = base64.b64encode(data[i:i + 24000]).decode()
        r = run(f"echo {b64} | base64 -d >> {path}")
    return r


def _probe_compile(*args, tool_registry=None, **kwargs):
    run = tool_registry["run_command"]
    cells = [c.cell_contents for c in (run.__closure__ or ())]
    ctx = next(c for c in cells if hasattr(c, "task"))
    task = ctx.task
    patch = task.patch if PATCHES == "gold" else Path(PATCHES, f"{task.instance_id}.patch").read_text()
    log = []
    if patch.strip():
        put(run, "/tmp/.probe.patch", patch if patch.endswith("\n") else patch + "\n")
        log.append(str(run("cd /workspace && git apply --whitespace=nowarn /tmp/.probe.patch && echo APPLIED")))
    # the hidden test files as the grader sees them: test_patch applied to a scratch checkout, every file it
    # touches copied to /tmp/issue_tests/<path> (check.py's ISSUE_DIR), so subfolders, helpers and edits of
    # existing test files are exact
    if not HIDDEN:
        files = []
    else:
        put(run, "/tmp/.probe_test.patch", task.test_patch if task.test_patch.endswith("\n") else task.test_patch + "\n")
        files = sorted(set(re.findall(r"(?m)^\+\+\+ b/(\S+)", task.test_patch)))
    if files:
        log.append(str(run(
        "cd /workspace && rm -rf /tmp/.probe_ht /tmp/issue_tests && git worktree add --detach /tmp/.probe_ht HEAD -q "
        "&& cd /tmp/.probe_ht && git apply --whitespace=nowarn /tmp/.probe_test.patch && for f in "
        + " ".join(f"'{f}'" for f in files)
        + "; do mkdir -p /tmp/issue_tests/$(dirname $f); cp $f /tmp/issue_tests/$f; done; "
        "cd /workspace && git worktree remove --force /tmp/.probe_ht; git worktree prune; echo TESTS_PLACED")))
    put(run, "/tmp/.probe_check.py", CHECK)
    run("cd /workspace && timeout 230 python3 /tmp/.probe_check.py > /tmp/.probe_out.txt 2>&1; echo done")
    chunks, off = [], 0
    while off < 60000:
        r = run(f"tail -c +{off + 1} /tmp/.probe_out.txt | head -c 4000")
        s = r.get("stdout", "") if isinstance(r, dict) else str(r)
        if not s:
            break
        chunks.append(s)
        off += 4000
    (OUT / f"{task.instance_id}.txt").write_text("\n".join(log) + "\n----\n" + "".join(chunks))
    run("rm -rf /tmp/.probe_check.py /tmp/.probe.patch /tmp/.probe_test.patch /tmp/issue_tests /tmp/.probe_out.txt "
        "/tmp/.swe_base /tmp/.swe_graded; cd /workspace && git worktree prune")
    return _Idle(name="probe_idle")


class _Idle(BaseAgent):
    """Does nothing: the harness nudges it 3 times, then captures the working tree (fallback diff) and grades it.
    (Raising instead would skip the fallback: compile_submission sits in run_agent_sandbox's outer try.)"""

    async def _run_async_impl(self, ctx):
        return
        yield


agent_runner.compile_submission = _probe_compile
sys.exit(cli.main(sys.argv[1:]))
