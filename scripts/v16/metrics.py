"""(Superseded by scripts/eval/metrics.py, which covers every run.) v16 per-task metrics and failure taxonomy (docs/v16_plan.md, guide section 'What to instrument').

usage: python3 scripts/v16/metrics.py results/<run> [results/<run2> ...] [--set valid112|all|valid47] [--task-ids ...]

Per task (written to results/<run>/v16_metrics.csv):
  localization: gold (reference-patch) core files; whether the agent looked at one (any call argument or command
    naming it), whether its patch touched one, and touched a gold function (innermost def/class of changed lines);
    rank of the first gold file in the first `search` output.
  patch creation: time to first edit, edits, failed edits (edit_file errors, EDIT UNDONE, refused edits), diff lines.
  verification: pytest runs, test runs after the first edit.
  efficiency: tool calls, wall time, peak prompt tokens, repeated identical calls, text-only replies, nudges.
  end: submitted / stopped / time_limit / tool_budget / context_overflow / error; resolved.
  label: OK | EXEC:<why> (overflow, time, budget, error, empty patch, setup failed) | SEARCH (patch touches no gold
    core file; SEARCH-seen when the agent looked at one) | REASONING (touches a gold file, still wrong).
Prints one summary block per run (side by side). Resolved counts here are for diagnosis only; report scores from
results/run_summary.html.
"""
from __future__ import annotations

import csv
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts" / "eval"))   # atif_events, patch_targets
import atif_events  # noqa: E402
from patch_targets import changed_targets  # noqa: E402

DOCS = ("docs/", "docs_src/", "examples/", "docs_src")
EDIT_CMD = re.compile(r"^\s*(edit|insert)\s+\S+\s+\d+")
WRITE_CMD = re.compile(r"(cat\s*>\s*|tee\s+|>\s*)(/workspace/)?[\w./-]+\.py\b|sed\s+-i|python3?\s+-\s*<<.*open\(")


def load_tasks():
    out = {}
    for line in open(ROOT / "competition_data" / "tasks.jsonl"):
        t = json.loads(line)
        out[t["instance_id"]] = t
    return out


_gold_cache: dict[str, dict] = {}


def gold(task):
    tid = task["instance_id"]
    if tid not in _gold_cache:
        tg = changed_targets(tid, task["patch"])
        core = {p: f for p, f in tg.items() if not p.startswith(DOCS)} or tg
        _gold_cache[tid] = core
    return _gold_cache[tid]


def end_reason(row, submitted):
    e = row.get("error") or ""
    if "ContextWindowExceeded" in e:
        return "context_overflow"
    if "session timeout" in e or "time" in e.lower() and "budget" in e.lower():
        return "time_limit"
    if "tool call budget" in e:
        return "tool_budget"
    if e:
        return "error"
    return "submitted" if submitted else "stopped"


def is_edit(c):
    if c.tool in ("edit_file", "write_file"):
        return True
    if c.tool == "run_command":
        cmd = c.command
        return bool(EDIT_CMD.match(cmd) or WRITE_CMD.search(cmd)) and "/tmp/" not in cmd.split("<<")[0]
    return False


def edit_failed(c):
    r = c.peer.content if c.peer else ""
    if c.tool in ("edit_file", "write_file"):
        return c.peer is not None and c.peer.is_error
    return any(s in r for s in ("EDIT UNDONE", "are not inside", "No new text received", "No file ", "must be a line number"))


def task_metrics(run: Path, row, task):
    tid = row["instance_id"]
    tr = run / "traces" / f"trace_{tid}.json"
    ev = atif_events.load(tr) if tr.exists() else []
    calls = [e for e in ev if e.kind == "call"]
    g = gold(task)
    gfiles = set(g)
    patch_p = run / "patches" / f"{tid}.patch"
    patch = patch_p.read_text() if patch_p.exists() else ""
    agent = changed_targets(tid, patch) if patch.strip() else {}
    touched = gfiles & set(agent)
    gfuncs = {(p, f) for p, fs in g.items() for f in fs}
    afuncs = {(p, f) for p, fs in agent.items() for f in fs}
    blob = "\n".join(json.dumps(c.args) for c in calls)
    seen = sorted(p for p in gfiles if p in blob or Path(p).name in blob)
    search_rank = ""
    for c in calls:
        if c.tool == "run_command" and c.command.strip().startswith("search") and c.peer:
            out = c.peer.content
            try:
                out = json.loads(out).get("stdout", out)
            except Exception:
                pass
            files = re.findall(r"^(\S+\.py) \(\d+ lines\)$", out, re.M)
            ranks = [i + 1 for i, f in enumerate(files) if f in gfiles]
            search_rank = ranks[0] if ranks else 0
            break
    edits = [c for c in calls if is_edit(c)]
    first_edit = round(edits[0].t) if edits else ""
    tests = [c for c in calls if c.tool == "run_command" and "pytest" in c.command]
    tests_after = [c for c in tests if edits and c.t > edits[0].t]
    keys = Counter((c.tool, json.dumps(c.args, sort_keys=True)) for c in calls)
    repeats = sum(v - 1 for v in keys.values() if v > 1)
    peak = max((p for p in (atif_events.prompt_tokens(r) for r in atif_events.responses(ev).values()) if p), default=0)
    submitted = any(c.tool == "submit_patch" for c in calls)
    end = end_reason(row, submitted)
    setup_ok = any(c.tool == "run_skill_script" and c.peer and "Installed shell commands" in c.peer.content for c in calls)
    uses_skill = any(c.tool == "run_skill_script" and "setup" in json.dumps(c.args) for c in calls)
    diff_lines = sum(1 for l in patch.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
    resolved = str(row.get("resolved")).lower() == "true"
    if resolved:
        label = "OK"
    elif end == "context_overflow":
        label = "EXEC:overflow"
    elif end == "time_limit":
        label = "EXEC:time"
    elif end == "tool_budget":
        label = "EXEC:budget"
    elif end == "error":
        label = "EXEC:error"
    elif not patch.strip():
        label = "EXEC:no-patch"
    elif not touched:
        label = "SEARCH-seen" if seen else "SEARCH"
    else:
        label = "REASONING"
    return dict(
        task=tid, resolved=int(resolved), label=label, end=end,
        gold_files=len(gfiles), gold_seen=int(bool(seen)), gold_touched=int(bool(touched)),
        gold_func_touched=int(bool(gfuncs & afuncs)), search_rank=search_rank,
        files_touched=len(agent), diff_lines=diff_lines,
        first_edit_s=first_edit, edits=len(edits), failed_edits=sum(1 for c in edits if edit_failed(c)),
        tests=len(tests), tests_after_edit=len(tests_after),
        calls=len(calls), duration_s=round(float(row.get("duration_seconds") or 0)), peak_prompt=peak,
        repeats=repeats, text_replies=sum(1 for e in ev if e.kind in ("text", "final")),
        nudges=sum(1 for e in ev if e.kind == "nudge"),
        setup=("ok" if setup_ok else "failed") if uses_skill else "",
    )


def summarize(rows):
    n = len(rows)
    if not n:
        return {}
    pct = lambda k: "%d (%d%%)" % (sum(r[k] for r in rows), round(100 * sum(r[k] for r in rows) / n))
    med = lambda k: (statistics.median([r[k] for r in rows if r[k] != ""]) if any(r[k] != "" for r in rows) else "-")
    lab = Counter(r["label"] for r in rows)
    ends = Counter(r["end"] for r in rows)
    sr = [r["search_rank"] for r in rows if r["search_rank"] != ""]
    s = {
        "tasks": n,
        "resolved (diagnostic)": pct("resolved"),
        "label OK": lab["OK"],
        "label REASONING (gold file touched, wrong)": lab["REASONING"],
        "label SEARCH (no gold file touched)": lab["SEARCH"] + lab["SEARCH-seen"],
        "  of which looked at a gold file": lab["SEARCH-seen"],
        "label EXEC (overflow/time/budget/error/no patch)": sum(v for k, v in lab.items() if k.startswith("EXEC")),
        "  EXEC detail": ", ".join("%s %d" % (k[5:], v) for k, v in lab.most_common() if k.startswith("EXEC")) or "-",
        "gold file looked at": pct("gold_seen"),
        "gold file touched": pct("gold_touched"),
        "gold function touched": pct("gold_func_touched"),
        "first search: gold file rank 1 / top3 / missing": ("%d / %d / %d of %d" % (
            sum(1 for x in sr if x == 1), sum(1 for x in sr if 1 <= x <= 3), sum(1 for x in sr if x == 0), len(sr))
            if sr else "-"),
        "ends": ", ".join("%s %d" % kv for kv in ends.most_common()),
        "median first edit (s)": med("first_edit_s"),
        "edits / failed edits (total)": "%d / %d" % (sum(r["edits"] for r in rows), sum(r["failed_edits"] for r in rows)),
        "tasks with a test run after editing": sum(1 for r in rows if r["tests_after_edit"]),
        "median tool calls": med("calls"),
        "median duration (s)": med("duration_s"),
        "median / max peak prompt": "%s / %s" % (med("peak_prompt"), max(r["peak_prompt"] for r in rows)),
        "repeated identical calls (total)": sum(r["repeats"] for r in rows),
        "median diff lines": med("diff_lines"),
        "setup failed (tasks)": sum(1 for r in rows if r["setup"] == "failed"),
    }
    return s


def main(argv):
    runs, ids, set_name, i = [], None, "valid112", 0
    while i < len(argv):
        a = argv[i]
        if a == "--set":
            set_name, i = argv[i + 1], i + 2
        elif a == "--task-ids":
            ids, i = set(), i + 1
            while i < len(argv) and not argv[i].startswith("--"):
                ids.add(argv[i])
                i += 1
        else:
            runs.append(Path(a))
            i += 1
    tasks = load_tasks()
    allowed = None
    if set_name != "all":
        f = {"valid112": "gradeable_correct_deps.txt", "valid47": "valid47.txt"}[set_name]
        allowed = set((ROOT / "task_lists" / f).read_text().split())
    summaries = {}
    for run in runs:
        rows_in = [json.loads(l) for l in open(run / "task_results.jsonl")] if (run / "task_results.jsonl").exists() else []
        if not rows_in:   # run in progress: merge group results
            for p in sorted(run.glob("groups/*/task_results.jsonl")):
                rows_in += [json.loads(l) for l in open(p)]
        rows_all = [task_metrics(run, r, tasks[r["instance_id"]]) for r in rows_in if r["instance_id"] in tasks]
        if rows_all:
            with open(run / "v16_metrics.csv", "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_all[0]))
                w.writeheader()
                w.writerows(rows_all)
        rows = [r for r in rows_all if (allowed is None or r["task"] in allowed) and (ids is None or r["task"] in ids)]
        summaries[run.name] = summarize(rows)
    keys = list(next((s for s in summaries.values() if s), {}).keys())
    names = list(summaries)
    width = max(len(k) for k in keys) if keys else 10
    print("set: %s%s" % (set_name, " + task ids" if ids else ""))
    print("%-*s  %s" % (width, "", "  |  ".join(names)))
    for k in keys:
        print("%-*s  %s" % (width, k, "  |  ".join(str(summaries[n].get(k, "-")) for n in names)))


if __name__ == "__main__":
    main(sys.argv[1:])
