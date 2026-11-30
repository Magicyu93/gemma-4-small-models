#!/usr/bin/env python
"""Per-phase statistics for swegemma eval runs: where each task's tool calls, time and context went, what the
reviewer sub-agent decided, and how the run ended.

usage: python scripts/phase_stats.py results/<run> [results/<run2> ...] [--no-write] [--task-ids ID ...]
  one run:   writes results/<run>/phase_stats.csv (one row per task) and phase_stats.md (summary), prints the summary
  several:   does the same for each, then prints the summaries side by side
  --task-ids: only these tasks (e.g. to compare a smoke test with full runs on the same tasks); implies --no-write

Reads results/<run>/traces/trace_<task>.json (via scripts/eval/atif_events.py) and results/<run>/task_results.jsonl,
plus task_lists/gradeable_correct_deps.txt and valid47.txt for the subset scores.

Phases (coder calls; the labels follow the v8 protocol, older submissions only get locate/execute/check):
  locate   read_file / searches before the first successful edit
  plan     run_command writing the todo list (cat > /tmp/todo.md)
  execute  edit_file / write_file / edit skill, and reads or searches after the first edit
  check    pytest, python -c, ticking the todo list (sed -i ... todo.md), the verify skill called by the coder
  review   the coder's call of a reviewer sub-agent (a sub-agent whose name contains "review", or v9's reviewer,
           which is named submit_patch); the sub-agent's
           own calls are counted separately (sub-agent calls, review calls)
  delegate the coder's call of any other sub-agent (e.g. v0's code_analyzer_agent)
  replan   run_command appending to the todo list (cat >> /tmp/todo.md), after a failed review
  submit   submit_patch by the coder (the real tool, not a sub-agent of that name)
  text     a coder response with no tool call (it costs a harness continuation nudge)
  other    anything else (get_status, load_skill, ...)
v12 pipeline agents (planner, todo_writer) run before the coder at the top level, not as a tool call: all their
calls and time count as phase plan, and the coder's first response starts after them. Plan metrics: planner runs
(more than 1 = re-planned after a nudge), items in the first plan, todo file written by todo_writer, and the last
check.py todo line ("TODO (/tmp/todo.md): X of Y done").
Seconds: each coder response gets the wall time from the end of the previous coder step (task start, previous
result) to the end of its last result, split evenly over its calls. A review call's time covers the whole review.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "eval"))   # atif_events lives in scripts/eval/
import atif_events  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PHASES = ["locate", "plan", "execute", "check", "review", "delegate", "replan", "submit", "text", "other"]
HARNESS_AUTHORS = {"", "harness", "user"}
PIPELINE_AUTHORS = {"planner", "todo_writer", "test_writer", "explorer", "test_scout", "locator"}   # v12-v14 pipeline steps before the coder (v13/v14: executor)
# example names from the v8 prompts; a call containing one copied the example instead of using real names
PLACEHOLDERS = ("pkg/mod.py", "pkg.mod", "test_mod.py")
# v9 prompts use upper-case template words instead of example names; copying one literally is a slip too
TEMPLATE_WORDS = re.compile(r'\bREQUIREMENT\b|\bTESTFILE\b|import MODULE\b|-k WORD\b|"NAME"|"OTHER"|ISSUE TEXT')
FREE_TOOLS = {"submit_patch", "get_status", "list_skills", "load_skill"}
REJECTED_SKILL_CODES = {"SKILL_NOT_FOUND", "SCRIPT_NOT_FOUND", "INVALID_ARGUMENTS"}
SEARCH_TOOLS = {"read_file", "run_command", "search_similar_code", "get_code_neighbors", "get_code_subgraph"}


def read_ids(name: str) -> set[str]:
    p = ROOT / "task_lists" / name
    return set(p.read_text().split()) if p.exists() else set()


def end_reason(row: dict, submitted: bool) -> str:
    e = row.get("error") or ""
    if "ContextWindowExceeded" in e:
        return "context_overflow"
    if "session timeout" in e:
        return "time_limit"
    if "tool call budget" in e:
        return "tool_budget"
    if e:
        return "error"
    return "submitted" if submitted else "stopped"


def call_phase(c: atif_events.Event, edited: bool, subagents: set[str]) -> str:
    tool, cmd = c.tool, c.command
    if tool in subagents:
        # v9 names its reviewer submit_patch, so the coder's submit runs a review
        return "review" if ("review" in tool or tool == "submit_patch") else "delegate"
    if tool == "submit_patch":
        return "submit"
    if tool in ("edit_file", "write_file"):
        return "execute"
    if tool == "run_skill_script":
        skill = str(c.args.get("skill_name", ""))
        if "verify" in skill or "check" in skill:
            return "check"
        if skill in ("locate", "find"):
            return "locate"
        return "execute" if "edit" in skill else "other"
    if tool == "run_command":
        if re.search(r"cat\s*>\s*/tmp/todo\.md", cmd):
            return "plan"
        if re.search(r"cat\s*>>\s*/tmp/todo\.md", cmd):
            return "replan"
        if "pytest" in cmd or re.search(r"sed -i[^;|]*todo\.md", cmd) or re.search(r"python3? -c", cmd):
            return "check"
    if tool in SEARCH_TOOLS:
        return "execute" if edited else "locate"
    return "other"


def is_malformed(c: atif_events.Event) -> bool:
    """ADK rejected the call before it reached the tool (e.g. a mandatory argument missing)."""
    if c.peer is None:
        return False
    err = c.peer.result_json().get("error")
    return isinstance(err, str) and err.startswith("Invoking `")


def harness_counted(c: atif_events.Event, subagents: set[str]) -> bool:
    """Whether swegemma's tool_calls count includes this call: it leaves out submit_patch, the sub-agent
    (AgentTool) calls themselves, the free status/skill-listing tools, calls refused after the budget ran out,
    skill calls rejected before running, and calls ADK rejected."""
    if c.tool in FREE_TOOLS or c.tool in subagents or is_malformed(c):
        return False
    j = c.peer.result_json() if c.peer is not None else {}
    return j.get("error_type") != "BudgetExceeded" and j.get("error_code") not in REJECTED_SKILL_CODES


def verdict_of(text: str) -> tuple[str, bool]:
    """('PASS'|'FAIL'|'REFUSED'|'DONE'|'NONE', claims_submitted) from a review reply.
    v8 replies 'REVIEW: PASS (submitted)' etc.; v9 replies 'SUBMITTED' (-> PASS) or 'NOT SUBMITTED' (-> FAIL)."""
    m = re.search(r"REVIEW:\s*\**\s*([A-Z]+)", text or "")
    if m:
        return m.group(1), "submitted" in text[m.start():m.start() + 60].lower()
    if re.search(r"\bNOT\s+SUBMITTED\b", text or ""):
        return "FAIL", False
    if re.search(r"\bSUBMITTED\b", text or ""):
        return "PASS", True
    return "NONE", False


def analyse_task(trace: Path, row: dict) -> dict:
    events = atif_events.load(trace)
    model_events = [e for e in events if e.kind in atif_events.MODEL_KINDS]
    coder = next((e.author for e in model_events if e.author not in PIPELINE_AUTHORS), "swe_agent")
    subagents = {e.author for e in model_events
                 if e.author not in HARNESS_AUTHORS and e.author != coder and e.author not in PIPELINE_AUTHORS}
    calls = [e for e in events if e.kind == "call"]
    coder_calls = [c for c in calls if c.author == coder]

    # phases, in order
    edited = False
    phase: dict[int, str] = {}
    for c in coder_calls:
        phase[id(c)] = call_phase(c, edited, subagents)
        if c.tool in ("edit_file", "write_file") or (c.tool == "run_skill_script" and "edit" in str(c.args.get("skill_name", ""))):
            if c.peer is not None and not c.peer.is_error:
                edited = True

    # time per phase, from coder responses
    secs = Counter()
    ncalls = Counter(phase.values())
    resps = atif_events.responses(events)
    coder_resps = [(r, evs) for r, evs in sorted(resps.items()) if evs[0].author == coder]
    nudge_ts = sorted(e.t for e in events if e.kind == "nudge")
    # v12 pipeline (planner, todo_writer): its calls and time are phase plan
    pipe_resps = [(r, evs) for r, evs in sorted(resps.items()) if evs[0].author in PIPELINE_AUTHORS]
    pipe_end_ts = []
    pstart = 0.0
    for r, evs in pipe_resps:
        rcalls = [e for e in evs if e.kind == "call"]
        end = max([e.t for e in evs] + [c.peer.t for c in rcalls if c.peer is not None])
        start = max([pstart] + [t for t in nudge_ts if t <= evs[0].t]
                    + [e.t for e in events if e.author == coder and e.t <= evs[0].t][-1:])
        secs["plan"] += max(0.0, end - start)
        ncalls["plan"] += len(rcalls)
        pstart = end
        pipe_end_ts.append(end)
    planner_finals = [e for e in events if e.author == "planner" and e.kind in ("final", "text")
                      and not any(x.kind == "call" for x in resps.get(e.resp, []))]
    first_plan = planner_finals[0].content if planner_finals else ""
    todo_file = any(c.author in ("todo_writer", "planner") and c.tool == "run_command" and re.search(r"cat\s*>\s*/tmp/todo\.md", c.command)
                    and c.peer is not None and not c.peer.is_error for c in calls)
    todo_lines = [m.group(1) + "/" + m.group(2) for e in events if e.kind == "result" and e.author == coder
                  for m in [re.search(r"TODO \(/tmp/todo\.md\): (\d+) of (\d+) done", e.content)] if m]
    issue_test = any(c.tool == "run_command" and re.search(r"cat\s*>\s*/tmp/test_issue\.py", c.command)
                     and c.peer is not None and not c.peer.is_error for c in calls)
    checks = [e.content for e in events if e.kind == "result" and e.tool == "run_skill_script"
              and "CHECK RESULT" in e.content]
    bt_base = next((("fails" if "without your change: FAILS" in c else "passes" if "without your change: PASSES" in c
                     else "") for c in checks if "without your change:" in c), "")
    last_check = re.search(r"CHECK RESULT: (\w+)", checks[-1]).group(1) if checks else ""
    prev_end, text_replies = 0.0, 0
    peak, peak_phase, last_pt = 0, "", None
    t_first_edit = t_first_review = None
    for r, evs in coder_resps:
        start = max([prev_end] + [t for t in nudge_ts if t <= evs[0].t] + [t for t in pipe_end_ts if t <= evs[0].t])
        rcalls = [e for e in evs if e.kind == "call"]
        end = max([e.t for e in evs] + [c.peer.t for c in rcalls if c.peer is not None])
        dur = max(0.0, end - start)
        phases_here = [phase[id(c)] for c in rcalls] or ["text"]
        if not rcalls:
            text_replies += 1
            ncalls["text"] += 1
        for p in phases_here:
            secs[p] += dur / len(phases_here)
        pt = atif_events.prompt_tokens(evs)
        if pt is not None:
            last_pt = pt
            if pt > peak:
                peak, peak_phase = pt, phases_here[0]
        for c in rcalls:
            if t_first_edit is None and phase[id(c)] == "execute" and c.tool in ("edit_file", "write_file"):
                t_first_edit = c.t
            if t_first_review is None and phase[id(c)] == "review":
                t_first_review = c.t
        prev_end = end

    # todo list
    plan_cmds = [c.command for c in coder_calls if phase[id(c)] == "plan"]
    replan_cmds = [c.command for c in coder_calls if phase[id(c)] == "replan"]
    item = re.compile(r"^\s*(?:- \[ \]|-?\s*\d+[.)])", re.M)    # v8 '- [ ] 1. ...', v9 '1. ...'
    todo_planned = sum(len(item.findall(cmd)) for cmd in plan_cmds[:1])
    todo_added = sum(len(item.findall(cmd)) for cmd in replan_cmds)

    # reviews
    reviews = []
    for c in coder_calls:
        if phase[id(c)] not in ("review", "delegate"):
            continue
        end_t = c.peer.t if c.peer is not None else float("inf")
        inner = [e for e in events if e.author == c.tool and c.t <= e.t <= end_t]
        inner_calls = [e for e in inner if e.kind == "call"]
        verify = [m.group(1) for e in inner if e.kind == "result" and e.tool == "run_skill_script"
                  for m in [re.search(r"VERIFY RESULT: (\w+)", e.content)] if m]
        reply = next((e.content for e in reversed(inner) if e.kind in ("final", "text") and ("REVIEW:" in e.content or "SUBMITTED" in e.content)), "")
        if not reply and c.peer is not None and ("REVIEW:" in c.peer.content or "SUBMITTED" in c.peer.content):
            reply = c.peer.content
        v, claimed = verdict_of(reply)
        did_submit = any(e.tool == "submit_patch" and e.peer is not None and not e.peer.is_error for e in inner_calls)
        if phase[id(c)] == "delegate":
            continue
        reviews.append({"verdict": v, "verify": verify[0] if verify else "-", "claimed_submit": claimed,
                        "submitted": did_submit, "calls": len(inner_calls),
                        "seconds": (end_t - c.t) if c.peer is not None else 0.0})

    # the real submit_patch (in v9 the coder's submit_patch is the reviewer sub-agent, not a submit)
    submitted = any(c.tool == "submit_patch" and c.peer is not None and not c.peer.is_error
                    and not (c.tool in subagents and c.author == coder) for c in calls)
    reason = end_reason(row, submitted)

    # protocol slips
    seen, repeats = set(), 0
    for c in coder_calls:
        k = (c.tool, json.dumps(c.args, sort_keys=True))
        repeats += k in seen
        seen.add(k)
    edit_not_found = sum(1 for c in coder_calls if c.tool == "edit_file" and c.peer is not None and c.peer.is_error
                         and "not found" in c.peer.content.lower())
    malformed = sum(1 for c in calls if is_malformed(c))
    placeholder = sum(1 for c in calls if any(p in json.dumps(c.args) for p in PLACEHOLDERS)
                      or TEMPLATE_WORDS.search(" ".join(str(v) for v in c.args.values())))
    last_coder = next((phase[id(c)] for c in reversed(coder_calls)), "none")

    out = {
        "task": row.get("instance_id") or trace.stem.removeprefix("trace_"),
        "resolved": bool(row.get("resolved")),
        "end": reason,
        "duration_s": round(row.get("duration_seconds") or 0),
        "patch_size": row.get("agent_patch_size"),
        "tool_calls_row": row.get("tool_calls"),
        "tool_calls_trace": sum(1 for c in calls if harness_counted(c, subagents)),
        "coder_calls": len(coder_calls),
        "subagent_calls": len(calls) - len(coder_calls),
        "coder_responses": len(coder_resps),
        "nudges": len(nudge_ts),
        "text_replies": text_replies,
        "t_first_edit": round(t_first_edit) if t_first_edit is not None else "",
        "t_first_review": round(t_first_review) if t_first_review is not None else "",
        "peak_prompt": peak or "",
        "peak_phase": peak_phase,
        "last_prompt": last_pt or "",
        "last_phase": last_coder,
        "todo_written": bool(plan_cmds) or todo_file,
        "planner_runs": len(planner_finals),
        "plan_items": len(re.findall(r"^\s*\d+[.)]\s", first_plan, re.M)),
        "plan_has_form": "PLAN" in first_plan,
        "todo_last_check": todo_lines[-1] if todo_lines else "",
        "issue_test_written": issue_test,
        "issue_test_base": bt_base,
        "last_check": last_check,
        "todo_planned": todo_planned,
        "todo_added": todo_added,
        "reviews": len(reviews),
        "verify_seq": ",".join(r["verify"] for r in reviews),
        "verdict_seq": ",".join(r["verdict"] for r in reviews),
        "last_verdict": reviews[-1]["verdict"] if reviews else "",
        "review_submitted": any(r["submitted"] for r in reviews),
        "claimed_submit_no_call": sum(r["claimed_submit"] and not r["submitted"] for r in reviews),
        "review_calls": sum(r["calls"] for r in reviews),
        "review_s": round(sum(r["seconds"] for r in reviews)),
        "edit_not_found": edit_not_found,
        "repeat_calls": repeats,
        "malformed_calls": malformed,
        "placeholder_calls": placeholder,
    }
    for p in PHASES:
        out[f"n_{p}"] = ncalls.get(p, 0)
        out[f"s_{p}"] = round(secs.get(p, 0.0))
    return out


def analyse_run(run: Path, only: set[str] | None = None) -> list[dict]:
    rows = {}
    rp = run / "task_results.jsonl"
    if rp.exists():
        for line in rp.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                rows[d["instance_id"]] = d
    out = []
    for trace in sorted((run / "traces").glob("trace_*.json")):
        task = trace.stem.removeprefix("trace_")
        if only and task not in only:
            continue
        out.append(analyse_task(trace, rows.get(task, {"instance_id": task})))
    return out


def pct(n, d):
    return f"{n}/{d} ({100 * n / d:.0f}%)" if d else "0/0"


def med(xs):
    xs = [x for x in xs if x != "" and x is not None]
    return round(statistics.median(xs)) if xs else "-"


def p90(xs):
    xs = sorted(x for x in xs if x != "" and x is not None)
    return xs[min(len(xs) - 1, int(0.9 * len(xs)))] if xs else "-"


def summarize(name: str, tasks: list[dict]) -> dict:
    """Ordered {label: value} for the summary tables."""
    n = len(tasks)
    g112, v47 = read_ids("gradeable_correct_deps.txt"), read_ids("valid47.txt")
    res = [t for t in tasks if t["resolved"]]
    s: dict[str, object] = {"run": name, "tasks": n, "resolved": pct(len(res), n)}
    in_g = [t for t in tasks if t["task"] in g112]
    in_v = [t for t in tasks if t["task"] in v47]
    if in_g:
        s["resolved (gradeable112)"] = pct(sum(t["resolved"] for t in in_g), len(in_g))
    if in_v:
        s["resolved (valid47)"] = pct(sum(t["resolved"] for t in in_v), len(in_v))
    ends = Counter(t["end"] for t in tasks)
    for k in ("submitted", "stopped", "time_limit", "tool_budget", "context_overflow", "error"):
        res_k = sum(t["resolved"] for t in tasks if t["end"] == k)
        s[f"end: {k}"] = f"{ends.get(k, 0)} ({res_k} resolved)"
    s["median duration s"] = med([t["duration_s"] for t in tasks])
    s["median calls (coder + sub-agent)"] = f"{med([t['coder_calls'] for t in tasks])} + {med([t['subagent_calls'] for t in tasks])}"
    s["median responses / text replies / nudges per task"] = (
        f"{med([t['coder_responses'] for t in tasks])} / {med([t['text_replies'] for t in tasks])} / {med([t['nudges'] for t in tasks])}")
    s["median t first edit s"] = med([t["t_first_edit"] for t in tasks])
    for p in PHASES:
        reached = sum(t[f"n_{p}"] > 0 for t in tasks)
        if not reached:
            continue
        s[f"phase {p}: tasks / mean calls / mean s"] = (
            f"{reached} / {sum(t[f'n_{p}'] for t in tasks) / n:.1f} / {sum(t[f's_{p}'] for t in tasks) / n:.0f}")
    s["peak prompt median / p90 / max"] = (
        f"{med([t['peak_prompt'] for t in tasks])} / {p90([t['peak_prompt'] for t in tasks])} / "
        f"{max([t['peak_prompt'] for t in tasks if t['peak_prompt'] != ''], default='-')}")
    ov = Counter(t["last_phase"] for t in tasks if t["end"] == "context_overflow")
    if ov:
        s["overflow: last phase"] = ", ".join(f"{k} {v}" for k, v in ov.most_common())
    rev = [t for t in tasks if t["reviews"]]
    if rev:
        s["tasks reviewed"] = pct(len(rev), n)
        s["reviews total"] = sum(t["reviews"] for t in tasks)
        s["verify results"] = ", ".join(f"{k} {v}" for k, v in Counter(
            x for t in tasks for x in t["verify_seq"].split(",") if x).most_common())
        s["verdicts"] = ", ".join(f"{k} {v}" for k, v in Counter(
            x for t in tasks for x in t["verdict_seq"].split(",") if x).most_common())
        lv = Counter((t["last_verdict"], t["resolved"]) for t in rev)
        s["last verdict PASS: resolved / not (false PASS)"] = f"{lv[('PASS', True)]} / {lv[('PASS', False)]}"
        s["last verdict FAIL: resolved (false FAIL) / not"] = f"{lv[('FAIL', True)]} / {lv[('FAIL', False)]}"
        s["FAIL then PASS, resolved"] = sum(1 for t in rev if "FAIL" in t["verdict_seq"]
                                            and t["last_verdict"] == "PASS" and t["resolved"])
        s["reviewer submitted"] = sum(t["review_submitted"] for t in tasks)
        s["claimed submitted without submit_patch"] = sum(t["claimed_submit_no_call"] for t in tasks)
        s["mean review s / calls per reviewed task"] = (
            f"{sum(t['review_s'] for t in rev) / len(rev):.0f} / {sum(t['review_calls'] for t in rev) / len(rev):.1f}")
    s["tasks with todo list written"] = sum(t["todo_written"] for t in tasks)
    if any(t["planner_runs"] for t in tasks):
        s["tasks planned / plan in PLAN form / re-planned"] = (
            f"{sum(t['planner_runs'] > 0 for t in tasks)} / {sum(t['plan_has_form'] for t in tasks)} / "
            f"{sum(t['planner_runs'] > 1 for t in tasks)}")
        s["median plan items"] = med([t["plan_items"] for t in tasks if t["planner_runs"]])
        s["behaviour test written / fails before the change"] = (
            f"{sum(t['issue_test_written'] for t in tasks)} / {sum(t['issue_test_base'] == 'fails' for t in tasks)}")
        lc = Counter((t["last_check"] or "none", t["resolved"]) for t in tasks)
        s["last check PASS: resolved / not; FAIL: resolved / not"] = (
            f"{lc[('PASS', True)]} / {lc[('PASS', False)]}; {lc[('FAIL', True)]} / {lc[('FAIL', False)]}")
        lastc = [t["todo_last_check"] for t in tasks if t["todo_last_check"]]
        s["last check todo: all done / some open / no check"] = (
            f"{sum(1 for x in lastc if x.split('/')[0] == x.split('/')[1])} / "
            f"{sum(1 for x in lastc if x.split('/')[0] != x.split('/')[1])} / {len(tasks) - len(lastc)}")
    s["tasks copying prompt placeholders"] = sum(t["placeholder_calls"] > 0 for t in tasks)
    s["edit old_string not found (total)"] = sum(t["edit_not_found"] for t in tasks)
    s["exact repeated calls (total)"] = sum(t["repeat_calls"] for t in tasks)
    s["malformed calls, rejected by ADK (total)"] = sum(t["malformed_calls"] for t in tasks)
    # task_results' count is stale for tasks that ran out of context, so they are left out of this check
    mism = [t["task"] for t in tasks if t["tool_calls_row"] is not None and t["end"] != "context_overflow"
            and t["tool_calls_row"] != t["tool_calls_trace"]]
    s["check: trace calls != task_results tool_calls (no overflow)"] = f"{len(mism)}" + (f" ({', '.join(mism[:5])})" if mism else "")
    return s


def render(summaries: list[dict]) -> str:
    keys = list(dict.fromkeys(k for s in summaries for k in s if k != "run"))
    head = "| | " + " | ".join(str(s["run"]) for s in summaries) + " |"
    lines = [head, "|---" * (len(summaries) + 1) + "|"]
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(str(s.get(k, "")) for s in summaries) + " |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--no-write", action="store_true", help="only print; do not write phase_stats.csv/.md")
    ap.add_argument("--task-ids", nargs="+", help="only these tasks (implies --no-write)")
    args = ap.parse_args()
    only = set(args.task_ids or [])
    args.no_write = args.no_write or bool(only)
    summaries = []
    for run in args.runs:
        if not (run / "traces").is_dir():
            print(f"skip {run}: no traces/", file=sys.stderr)
            continue
        tasks = analyse_run(run, only)
        if not tasks:
            print(f"skip {run}: no traces", file=sys.stderr)
            continue
        s = summarize(run.name, tasks)
        summaries.append(s)
        md = f"# phase stats: {run.name}\n\n{render([s])}\n"
        if not args.no_write:
            with open(run / "phase_stats.csv", "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(tasks[0].keys()))
                w.writeheader()
                w.writerows(tasks)
            (run / "phase_stats.md").write_text(md)
        if len(args.runs) == 1:
            print(md)
    if len(summaries) > 1:
        print(render(summaries))


if __name__ == "__main__":
    main()
