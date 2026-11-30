#!/usr/bin/env python3
"""Standard per-task evaluation of any eval run (v0 ... v16 and later): the diagnosis behind results/run_summary.html.
(scripts/eval/README.md maps the files in this folder.)

usage: python3 scripts/eval/metrics.py results/<run> [results/<run2> ...] [--set valid112|valid47|all] [--force]
  Prints the runs' summaries side by side. run_summary.py calls run_metrics() for every run and embeds the rows;
  report scores from results/run_summary.html, this printout is for a quick look.

Per task, four groups (COLS below is the order the HTML uses):
 1. identified: how far the agent got toward the reference ("gold") fix's location. ident =
      0 never looked at a gold file, 1 looked (a call argument or command names a gold file),
      2 its patch edits a gold file, 3 ... a gold function (innermost def/class of a changed line; module-level
      changes such as imports only count through lines),
      4 ... lines within LINE_SLACK lines of a gold changed line. Gold = the task's patch minus docs/examples.
 2. solved: resolved (grader: all test_patch tests pass); partial credit from the grader's test log against a
      baseline (the same tests run on the base code and on the gold patch, same env):
      target tests = fail on base, pass on gold; tgt_fixed = target tests the agent's patch makes pass;
      broken = tests that failed with the agent's patch but not on base (regressions).
      Base runs that crashed (no pytest summary) fall back to counts: target = gold's passed count.
 3. reason: one label per task, first match wins:
      OK          resolved
      NO-MODEL    harness error before the model was called (not an agent result)
      UNGRADED    no grader test log
      NO-PATCH    no change to a non-test file
      SEARCH      patch edits no gold file (ident 0-1)
      WRONG-SPOT  edits a gold file, but no gold function and no gold lines (ident 2)
      REGRESSION  right spot, breaks tests that passed on base
      PARTIAL     right spot, fixes some target tests
      WRONG-FIX   right spot, fixes no target test
    plus end (how the episode stopped: submitted / stopped / no_submit / time / overflow / tool_budget /
    turn_budget / harness) and flags (edit_loop = 3+ failed edits in a row, repeats = 5+ repeated identical
    calls, no_test_after_edit, tests_only = patch changes only test files, test_crash = grader log has no pytest
    summary, collect_error = the patch makes a test file fail to import (pytest file-level ERROR not on base),
    nudged = 3+ harness nudges, verified = a passing test run after the last successful edit; check scripts that
    print PASS count, even when they ran 0 tests).
    Test calls include writing a repro/test script under /tmp.
 5. pipeline stages (scripts/eval/stages.py; its columns are appended to COLS): localization (seen, aim), edit
    (p_level, recall / precision against gold, gold_sim), validation (val_*, reg_*), the statement's example
    (ex_run: run as given first / late, adapted only, never; scripts/eval/repro.py), and
    stage = the first stage that failed. Stage 1, the task itself, is scripts/eval/task_nature.py.
    wide_broken (scripts/eval/fullsuite/, only for the runs it was run on and tasks with a source patch, ''
    otherwise): tests of the repo's whole existing suite that pass on base, still pass with the gold patch, and
    fail with the agent's patch; wide_of = how many such tests the task has.
 4. budget: tool calls (explore / edit / test / other), failed edits, model calls, wall time, time to first edit,
    time to first look at a gold file, prompt + completion tokens summed over model calls, peak prompt,
    the activity in the last 20% of calls (last_phase).

Cached per run in results/<run>/eval_metrics.json (recomputed when the run's result files, the baseline or VERSION
change). Baseline: results/baseline/<env>_{empty,gold} when present (scripts/eval/baseline.sh), else
results/task_validity/runs/<env>_empty and <env>_gold1 (2026-11-16; env rebuilt 2026-11-17, a few rich tasks drift).
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RES = ROOT / "results"
sys.path.insert(0, str(HERE))
import atif_events  # noqa: E402
import stages  # noqa: E402
from patch_targets import changed_targets, is_test, parse_diff  # noqa: E402

VERSION = 16
LINE_SLACK = 3
DOCS = ("docs/", "docs_src/", "examples/")
LABELS = ["OK", "PARTIAL", "REGRESSION", "WRONG-FIX", "WRONG-SPOT", "SEARCH", "NO-PATCH", "UNGRADED", "NO-MODEL"]
ENDS = ["submitted", "stopped", "no_submit", "time", "overflow", "tool_budget", "turn_budget", "harness"]
COLS = ["label", "end", "ident", "resolved", "tgt_fixed", "tgt_total", "broken", "verified",
        "calls", "c_explore", "c_edit", "c_test", "c_other", "edits_failed", "llm_calls",
        "dur_s", "first_edit_s", "first_gold_s", "tok_prompt", "tok_completion", "peak_prompt",
        "repeats", "nudges", "patch_lines", "last_phase", "flags", "agents", "wide_broken", "wide_of", "wide_ids"] + stages.COLS

EDIT_TOOLS = ("edit_file", "write_file", "insert", "str_replace", "create_file")
EXPLORE_TOOLS = ("read_file", "view", "search", "list_files", "find", "grep", "list_dir")
EDIT_CMD = re.compile(r"^\s*(edit|insert)\s+\S+\s+\d+")
WRITE_CMD = re.compile(r"(cat\s*>\s*|tee\s+|>\s*)(/workspace/)?[\w./-]+\.py\b|sed\s+-i|python3?\s+-\s*<<.*open\(")
EXPLORE_CMD = re.compile(r"^\s*(cat|head|tail|grep|rg|find|ls|tree|view|search|wc|nl|git\s+(diff|log|show|status|grep)"
                         r"|sed\s+-n|awk)\b")
TEST_CMD = re.compile(r"pytest|scripts/check\.py|unittest|tox\b|run_tests")
TEST_SKILL = re.compile(r"verify|check|test|suite", re.I)
PYTEST_SUM = re.compile(r"\b(\d+) (passed|failed|errors?)\b.* in [\d.]+s|\bno tests ran\b")
GREEN = re.compile(r"CHECK( RESULT)?: PASS|^PASS\b", re.M)
RED = re.compile(r"\b[1-9]\d* (failed|errors?)\b|CHECK( RESULT)?: FAIL|Traceback \(most recent call last\)")
EDIT_FAIL_TEXT = ("EDIT UNDONE", "are not inside", "No new text received", "No file ", "must be a line number")


# ----------------------------------------------------------------------------------------------- inputs

def read_list(name):
    return {l.strip() for l in (ROOT / "task_lists" / name).read_text().split() if l.strip()}


_tasks = None


def tasks():
    global _tasks
    if _tasks is None:
        _tasks = {}
        for line in open(ROOT / "competition_data" / "tasks.jsonl"):
            t = json.loads(line)
            _tasks[t["instance_id"]] = t
    return _tasks


def run_env(run_dir: Path) -> str:
    info = (run_dir / "run_info.txt").read_text() if (run_dir / "run_info.txt").exists() else ""
    return "fixed" if "local_env/envs" in info or "fixed" in run_dir.name else "stock"


def result_files(run_dir: Path) -> list[Path]:
    """task_results.jsonl files of a run: the merged top-level file of a finished run, else the per-folder ones."""
    top = run_dir / "task_results.jsonl"
    if top.exists() and (run_dir / "summary.json").exists():
        return [top]
    return sorted(run_dir.glob("groups/*/task_results.jsonl")) or ([top] if top.exists() else [])


def find_file(run_dir: Path, sub: str, name: str) -> Path | None:
    p = run_dir / sub / name
    if p.exists():
        return p
    return next(iter(run_dir.glob(f"groups/*/{sub}/{name}")), None)


def parse_test_log(path: Path | None):
    """(failed test ids, counts dict, crashed) from a grader log; None when there is no log."""
    if path is None or not path.exists():
        return None
    t = path.read_text(errors="replace")
    failed = set(re.findall(r"^(?:FAILED|ERROR) (\S+)", t, re.M))
    counts = {}
    sums = re.findall(r"^=*\s*((?:\d+ \w+(?:, )?)+) in [\d.]+s", t, re.M)
    if sums:
        for n, k in re.findall(r"(\d+) (\w+)", sums[-1]):
            counts["error" if k.startswith("error") else k] = int(n)
    return failed, counts, not sums


# ----------------------------------------------------------------------------------------------- baseline

def baseline_dirs(env: str):
    new_e, new_g = RES / "baseline" / f"{env}_empty", RES / "baseline" / f"{env}_gold"
    if new_e.exists() and new_g.exists():
        return new_e, new_g
    old = RES / "task_validity" / "runs"
    return old / f"{env}_empty", old / f"{env}_gold1"


_baselines: dict[str, dict] = {}


def baseline(env: str) -> dict:
    """{task: (base parse, gold parse)} for the env, plus '__sig__'."""
    if env not in _baselines:
        e_dir, g_dir = baseline_dirs(env)
        logs = lambda d: {p.stem: p for p in d.glob("**/test_outputs/*.log")} if d.exists() else {}
        el, gl = logs(e_dir), logs(g_dir)
        b = {tid: (parse_test_log(el.get(tid)), parse_test_log(gl.get(tid))) for tid in set(el) | set(gl)}
        b["__sig__"] = f"{e_dir.relative_to(ROOT)}+{g_dir.relative_to(ROOT)}:{len(el)}/{len(gl)}"
        _baselines[env] = b
    return _baselines[env]


def _fails(t: str, failed: set) -> bool:
    """Test id t failed in a run with these FAILED/ERROR ids. A file-level ERROR (collection error, no '::')
    fails every test in the file; a file-level t fails when any test in it failed."""
    if t in failed:
        return True
    f = t.split("::", 1)[0]
    if "::" in t:
        return f in failed
    return any(x.startswith(f + "::") for x in failed)


def partial_credit(agent_log, base_gold):
    """(tgt_fixed, tgt_total, broken); '' where unknown. Ids are matched at file level when either side has a
    collection error for the file."""
    if agent_log is None or base_gold is None:
        return "", "", ""
    base, gold = base_gold
    if base is None or gold is None:
        return "", "", ""
    a_failed, a_counts, a_crash = agent_log
    b_failed, b_counts, b_crash = base
    g_failed, g_counts, _ = gold
    if b_crash:   # no names on base: compare pass counts with gold
        total = g_counts.get("passed", 0)
        return (0 if a_crash else min(a_counts.get("passed", 0), total)), total, ""
    target = {t for t in b_failed if not _fails(t, g_failed)}
    if a_crash:
        return 0, len(target), ""
    fixed = sum(1 for t in target if not _fails(t, a_failed))
    broken = sum(1 for t in a_failed if not _fails(t, b_failed))
    return fixed, len(target), broken


_wide = None
WIDE = RES / "fullsuite" / "wide.json"


def wide() -> dict:
    """Whole-suite regressions per run (scripts/eval/fullsuite/): {"base": {task: ...}, "runs": {run: {task: ...}}}"""
    global _wide
    if _wide is None:
        try:
            _wide = json.loads(WIDE.read_text())
        except (OSError, ValueError):
            _wide = {"base": {}, "runs": {}}
    return _wide


# ----------------------------------------------------------------------------------------------- calls

def gold_core(tid: str) -> tuple[dict, dict]:
    """({path: [functions]}, {path: [changed old-side lines]}) of the gold patch, docs excluded."""
    patch = tasks()[tid]["patch"]
    tg = changed_targets(tid, patch)
    core = {p: f for p, f in tg.items() if not p.startswith(DOCS)} or tg
    lines = {p: ls for p, ls in parse_diff(patch).items() if p in core}
    return core, lines


def classify(c) -> str:
    """explore | edit | test | other for one tool call (version-agnostic)."""
    tool = c.tool
    if tool in EDIT_TOOLS:
        return "edit"
    if tool in EXPLORE_TOOLS:
        return "explore"
    out = c.peer.content if c.peer else ""
    if tool == "run_command":
        cmd = c.command
        first = cmd.strip().split("\n", 1)[0]
        if TEST_CMD.search(first):
            return "test"
        if EDIT_CMD.match(cmd) or WRITE_CMD.search(first):
            # writing a repro / test script under /tmp is verification work, not a code edit
            return "test" if "/tmp/" in first.split("<<")[0] else "edit"
        if EXPLORE_CMD.match(cmd):
            return "explore"
        return "test" if PYTEST_SUM.search(out) else "other"
    if tool == "run_skill_script":
        name = " ".join(str(c.args.get(k, "")) for k in ("skill_name", "file_path", "script_path", "args"))
        if TEST_SKILL.search(name) or PYTEST_SUM.search(out):
            return "test"
        return "other"
    return "other"


def edit_failed(c) -> bool:
    if c.tool in EDIT_TOOLS:
        return c.peer is not None and c.peer.is_error
    r = c.peer.content if c.peer else ""
    return any(s in r for s in EDIT_FAIL_TEXT)


def green(c) -> bool:
    out = c.peer.content if c.peer else ""
    return bool((GREEN.search(out) or re.search(r"\b\d+ passed\b", out)) and not RED.search(out))


def end_reason(row, submitted: bool) -> str:
    e = row.get("error") or ""
    if not row.get("total_llm_calls") and e:
        return "harness"
    if "ContextWindowExceeded" in e:
        return "overflow"
    if "session timeout" in e or ("time" in e.lower() and "budget" in e.lower()):
        return "time"
    if "tool call budget" in e:
        return "tool_budget"
    if "turns budget" in e:
        return "turn_budget"
    if "without calling submit_patch" in e:
        return "no_submit"
    if e:
        return "harness"
    return "submitted" if submitted else "stopped"


# ----------------------------------------------------------------------------------------------- one task

def task_metrics(run_dir: Path, row: dict, env: str) -> dict:
    tid = row["instance_id"]
    tr = find_file(run_dir, "traces", f"trace_{tid}.json")
    try:
        ev = atif_events.load(tr) if tr else []
    except (OSError, ValueError):
        ev = []
    calls = [e for e in ev if e.kind == "call"]
    gfuncs_by_file, glines = gold_core(tid)
    gfiles = set(gfuncs_by_file)

    pp = find_file(run_dir, "patches", f"{tid}.patch")
    patch = pp.read_text(errors="replace") if pp else ""
    # a run that kept no patch files (the 2026-11-27 Kaggle kernels saved only the size): the patch is unknown, not empty
    patch_unknown = pp is None and bool(row.get("agent_patch_size"))
    agent = changed_targets(tid, patch) if patch.strip() else {}
    alines = parse_diff(patch) if patch.strip() else {}
    src_files = {p for p in alines if not is_test(p)}

    # 1. identified
    blob = "\n".join(json.dumps(c.args) for c in calls)
    looked = [p for p in gfiles if p in blob or Path(p).name in blob]
    touched = gfiles & set(agent)
    func_hit = any((set(gfuncs_by_file[p]) & set(agent[p])) - {"<module>"} for p in touched)  # imports: lines only
    line_hit = any(abs(a - g) <= LINE_SLACK for p in touched for a in alines.get(p, []) for g in glines.get(p, []))
    ident = 4 if line_hit else 3 if func_hit else 2 if touched else 1 if looked else 0
    first_gold = ""
    for c in calls:
        s = json.dumps(c.args)
        if any(p in s or Path(p).name in s for p in gfiles):
            first_gold = round(c.t)
            break

    # 2. solved
    agent_log = parse_test_log(find_file(run_dir, "test_outputs", f"{tid}.log"))
    resolved = bool(row.get("resolved"))
    tgt_fixed, tgt_total, broken = partial_credit(agent_log, baseline(env).get(tid))
    if resolved and tgt_total != "":
        tgt_fixed = tgt_total

    # 4. budget (needed by the label's flags)
    kinds = [classify(c) for c in calls]
    cnt = Counter(kinds)
    edits = [c for c, k in zip(calls, kinds) if k == "edit"]
    ok_edits = [c for c in edits if not edit_failed(c)]
    tests = [(c, green(c)) for c, k in zip(calls, kinds) if k == "test"]
    last_ok = ok_edits[-1].t if ok_edits else None
    verified = last_ok is not None and any(g and c.t > last_ok for c, g in tests)
    tests_after = edits and any(c.t > edits[0].t for c, _ in tests)
    run_fail = streak = 0
    for c in edits:
        streak = streak + 1 if edit_failed(c) else 0
        run_fail = max(run_fail, streak)
    keys = Counter((c.tool, json.dumps(c.args, sort_keys=True)) for c in calls)
    repeats = sum(v - 1 for v in keys.values() if v > 1)
    resps = atif_events.responses(ev)
    usages = [next((e.usage for e in r if e.usage), None) for r in resps.values()]
    usages = [u for u in usages if u]
    tok_p = sum(int(u.get("prompt_tokens") or 0) for u in usages)
    tok_c = sum(int(u.get("completion_tokens") or 0) for u in usages)
    peak = max((int(u.get("prompt_tokens") or 0) for u in usages), default=0)
    tail = kinds[-max(1, len(kinds) // 5):] if kinds else []
    last_phase = Counter(tail).most_common(1)[0][0] if tail else ""
    nudges = sum(1 for e in ev if e.kind == "nudge")
    by_author = Counter(c.author or "?" for c in calls)
    agents = " ".join(f"{a}:{n}" for a, n in by_author.most_common()) if len(by_author) > 1 else ""

    # 3. reason
    submitted = any(c.tool == "submit_patch" for c in calls)
    end = end_reason(row, submitted)
    if resolved:
        label = "OK"
    elif end == "harness" and not row.get("total_llm_calls"):
        label = "NO-MODEL"
    elif not src_files and not patch_unknown:
        label = "NO-PATCH"
    elif agent_log is None:
        label = "UNGRADED"
    elif ident <= 1:
        label = "SEARCH"
    elif ident == 2:
        label = "WRONG-SPOT"
    elif broken not in ("", 0):
        label = "REGRESSION"
    elif tgt_fixed not in ("", 0):
        label = "PARTIAL"
    else:
        label = "WRONG-FIX"
    flags = []
    if verified:
        flags.append("verified")
    if run_fail >= 3:
        flags.append("edit_loop")
    if repeats >= 5:
        flags.append("repeats")
    if edits and not tests_after:
        flags.append("no_test_after_edit")
    if patch.strip() and alines and not src_files:
        flags.append("tests_only")
    if agent_log is not None and agent_log[2]:
        flags.append("test_crash")
    base = (baseline(env).get(tid) or (None, None))[0]
    if agent_log is not None and base is not None and any(
            "::" not in t and not _fails(t, base[0]) for t in agent_log[0]):
        flags.append("collect_error")
    if nudges >= 3:
        flags.append("nudged")

    diff_lines = sum(1 for l in patch.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
    st = stages.task_stages(tid, tasks()[tid], gfuncs_by_file, glines, calls, kinds, [edit_failed(c) for c in calls],
                            patch, agent, ident, resolved, label, agent_log is not None)
    if patch_unknown and not resolved and st.get("stage") in ("FIX", "APPLY", "LOCALIZE", "NO-EDIT"):
        st["stage"] = "UNGRADED"   # these stages are judged from the final patch, which this run did not keep
    w = wide()["runs"].get(run_dir.name, {}).get(tid)      # only tasks with a source patch have one
    return dict(
        **st, wide_broken=w["broken"] if w else "", wide_of=w["of"] if w else "",
        wide_ids=" ".join(w["ids"][:3]) if w else "",
        label=label, end=end, ident=ident, resolved=int(resolved) if agent_log is not None or resolved else "",
        tgt_fixed=tgt_fixed, tgt_total=tgt_total, broken=broken, verified=int(verified),
        calls=len(calls), c_explore=cnt["explore"], c_edit=cnt["edit"], c_test=cnt["test"], c_other=cnt["other"],
        edits_failed=len(edits) - len(ok_edits), llm_calls=int(row.get("total_llm_calls") or 0),
        dur_s=round(float(row.get("duration_seconds") or 0)), first_edit_s=round(edits[0].t) if edits else "",
        first_gold_s=first_gold, tok_prompt=tok_p, tok_completion=tok_c, peak_prompt=peak,
        repeats=repeats, nudges=nudges, patch_lines=diff_lines, last_phase=last_phase,
        flags=" ".join(flags), agents=agents,
    )


# ----------------------------------------------------------------------------------------------- one run

def _sig(run_dir: Path, files: list[Path], env: str) -> str:
    st = [(str(f.relative_to(run_dir)), f.stat().st_size, int(f.stat().st_mtime)) for f in files]
    w = [WIDE.stat().st_size, int(WIDE.stat().st_mtime)] if run_dir.name in wide()["runs"] else []
    return json.dumps([VERSION, baseline(env)["__sig__"], st, w])


def run_metrics(run_dir: Path, force: bool = False) -> dict:
    """{task: {col: value}} for a run (cached in <run>/eval_metrics.json)."""
    files = result_files(run_dir)
    if not files:
        return {}
    env = run_env(run_dir)
    sig = _sig(run_dir, files, env)
    cache = run_dir / "eval_metrics.json"
    if not force and cache.exists():
        try:
            c = json.loads(cache.read_text())
            if c.get("sig") == sig:
                return c["rows"]
        except (OSError, ValueError):
            pass
    rows_in = {}
    for f in files:
        for line in f.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                rows_in[r["instance_id"]] = r
    out = {}
    for tid, r in rows_in.items():
        if tid in tasks():
            try:
                out[tid] = task_metrics(run_dir, r, env)
            except Exception as ex:   # one bad trace must not hide the run
                print(f"metrics: {run_dir.name} {tid}: {type(ex).__name__}: {ex}", file=sys.stderr)
    tmp = cache.with_name(f".{cache.name}.tmp")
    tmp.write_text(json.dumps({"sig": sig, "rows": out}))
    tmp.replace(cache)
    return out


# ----------------------------------------------------------------------------------------------- CLI summary

def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {}
    med = lambda k: statistics.median([r[k] for r in rows if r[k] != ""]) if any(r[k] != "" for r in rows) else "-"
    lab, ends = Counter(r["label"] for r in rows), Counter(r["end"] for r in rows)
    flags = Counter(f for r in rows for f in r["flags"].split())
    pc = [r for r in rows if r["tgt_total"] not in ("", 0)]
    lv = lambda c: " / ".join(str(sum(r[c] != "" and r[c] >= k for r in rows)) for k in (1, 2, 3))
    ed = [r for r in rows if r["val_n"] != ""]
    stg = Counter(r["stage"] for r in rows)
    return {
        "tasks": n,
        "resolved": sum(r["label"] == "OK" for r in rows),
        "ident >= looked / file / function / lines": " / ".join(
            str(sum(r["ident"] >= k for r in rows)) for k in (1, 2, 3, 4)),
        "target tests fixed (sum / of)": "%d / %d" % (sum(r["tgt_fixed"] for r in pc), sum(r["tgt_total"] for r in pc)),
        "tasks with a regression": sum(1 for r in rows if r["broken"] not in ("", 0)),
        "2 shown file / function / lines": lv("seen"),
        "2 aimed file / function / lines": lv("aim"),
        "3 patch file / function / lines": lv("p_level"),
        "4 edited / checked after / green / red": "%d / %d / %d / %d" % (
            len(ed), sum(r["val_n"] > 0 for r in ed), sum(r["val_last"] == "green" for r in ed),
            sum(r["val_last"] == "red" for r in ed)),
        "4 green: resolved / unresolved": "%d / %d" % (
            sum(r["val_last"] == "green" and r["label"] == "OK" for r in ed),
            sum(r["val_last"] == "green" and r["label"] != "OK" for r in ed)),
        "first failed stage": ", ".join(f"{k} {stg[k]}" for k in stages.STAGES if stg[k]),
        "labels": ", ".join(f"{k} {lab[k]}" for k in LABELS if lab[k]),
        "ends": ", ".join(f"{k} {ends[k]}" for k in ENDS if ends[k]),
        "flags": ", ".join(f"{k} {v}" for k, v in flags.most_common()),
        "median calls / explore / edit / test": " / ".join(str(med(k)) for k in ("calls", "c_explore", "c_edit", "c_test")),
        "median duration s / first edit s": f"{med('dur_s')} / {med('first_edit_s')}",
        "median prompt tok / completion tok / peak": f"{med('tok_prompt')} / {med('tok_completion')} / {med('peak_prompt')}",
    }


def main(argv):
    runs, set_name, force, i = [], "valid112", False, 0
    while i < len(argv):
        if argv[i] == "--set":
            set_name, i = argv[i + 1], i + 2
        elif argv[i] == "--force":
            force, i = True, i + 1
        else:
            runs.append(Path(argv[i]))
            i += 1
    allowed = None if set_name == "all" else read_list(
        {"valid112": "gradeable_correct_deps.txt", "valid47": "valid47.txt"}[set_name])
    sums = {}
    for run in runs:
        m = run_metrics(run, force)
        sums[run.name] = summarize([v for k, v in m.items() if allowed is None or k in allowed])
    keys = list(next((s for s in sums.values() if s), {}).keys())
    w = max((len(k) for k in keys), default=10)
    print(f"set: {set_name}")
    print("%-*s  %s" % (w, "", "  |  ".join(sums)))
    for k in keys:
        print("%-*s  %s" % (w, k, "  |  ".join(str(sums[n].get(k, "-")) for n in sums)))


if __name__ == "__main__":
    main(sys.argv[1:])
