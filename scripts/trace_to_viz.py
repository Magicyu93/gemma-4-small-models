#!/usr/bin/env python
"""Convert swegemma ATIF traces (results/<run>/traces/trace_<task>.json) into the Claude Code
stream-json shape that ~/Documents/playground/LLM-visualizer replays.

usage: python scripts/trace_to_viz.py [results/<run> ...] [--out viz]
       (no runs given: every results/*/ that has traces/)
writes viz/<run>/<task>__<PASS|FAIL>.jsonl, one folder per run and one file per task. The visualizer,
started with TRACES_DIR=viz (scripts/viz.sh does this), offers each folder as a run, then its tasks.

Mapping (ATIF step -> stream-json event):
  system_instruction          -> system/system_prompt (tool names from the trace in system/init)
  task_prompt                 -> user message (the task)
  agent step                  -> assistant message: event_type thinking -> thinking block,
                                 text/final -> text block, tool_calls -> tool_use blocks.
                                 A thinking step and the text/final step that follows it with the same
                                 timestamp are one model response, so they share a message id.
  observation                 -> user tool_result: the JSON result rendered as readable text (header, then
                                 stdout/content/diff with real line breaks; budget_warning as a
                                 "[harness: ...]" line), is_error for error results, raw_content = exact JSON
  continuation_nudge (system) -> system/harness nudge + the user message the model received
  metrics.prompt_tokens       -> system/context before each call (usage ratio of vLLM's 32768 window)
  ParallelAgent children      -> (from submission_snapshot/agent.yaml) a synthetic main-agent message with one Task
                                 call per child (the visualizer's fork, lanes A, B, ...); each child's events are
                                 nested under its call, and the call's result (the lane's last reply) follows its end.
  task_results.jsonl row      -> system/harness "context overflow: run ended" / "run ended: error", a verification
                                 note with the patch and test outcome, and the final result event.
"""
import argparse
import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

WINDOW = 32768  # vLLM max_model_len on the scorer


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def _block(v, ind: str = "") -> str:
    """A JSON value as indented key: value lines, strings with their real line breaks."""
    if isinstance(v, str):
        return "\n".join(ind + l for l in v.split("\n"))
    if isinstance(v, dict) and v:
        out = []
        for k, x in v.items():
            if isinstance(x, (dict, list)) and x or isinstance(x, str) and "\n" in x:
                out.append(f"{ind}{k}:\n{_block(x, ind + '  ')}")
            else:
                out.append(f"{ind}{k}: {x if isinstance(x, str) else json.dumps(x)}")
        return "\n".join(out)
    if isinstance(v, list) and v:
        return "\n".join(f"{ind}- " + _block(x, ind + "  ").lstrip() for x in v)
    return ind + json.dumps(v)


def render_observation(obs: str) -> tuple[str, bool]:
    """swegemma tool results are one-line JSON objects ({"status": .., "stdout": "a\\nb", ..}). The visualizer
    shows a tool result as plain text, so a JSON blob ends up as one clipped line. Turn it into the text a
    person would read: a short header, then each payload with its real line breaks. budget_warning becomes a
    `[harness: ...]` line, which the visualizer picks out as "appended by the harness".
    Returns (text, is_error)."""
    try:
        j = json.loads(obs)
    except Exception:
        return obs, False
    if not isinstance(j, dict):
        return obs, False
    j = dict(j)
    is_err = j.get("status") == "error" or "error" in j or "error_code" in j or "error_message" in j
    warn = j.pop("budget_warning", None)
    j.pop("status", None)
    head, body = [], []

    if is_err:
        kind = j.pop("error_type", None) or j.pop("error_code", None)
        msg = (j.pop("error_message", None) or j.pop("error", None) or "").strip()
        det = j.pop("details", None) or {}
        tag = f"ERROR {kind}" if kind else "ERROR"
        if isinstance(det, dict) and {"stdout", "stderr"} & det.keys():   # run_command with a non-zero exit
            out, err = det.get("stdout") or "", det.get("stderr") or ""
            head.append(f"{tag} · exit {det.get('exit_code')}")
            if msg and not (out.startswith(msg) or err.startswith(msg)):  # error_message is usually stdout's start
                body.append(msg)
            body.append(out if out.strip() else "(no stdout)")
            if err.strip():
                body.append("--- stderr ---\n" + err)
        else:
            head.append(f"{tag}: {msg}" if "\n" not in msg else f"{tag}:\n{msg}")
            if det:
                j["details"] = det
    elif "raw" in j and len(j) == 1:                                  # list_skills: HTML-escaped XML
        body.append(html.unescape(j.pop("raw")))
    elif "content" in j and "filepath" in j:                          # read_file
        rng = f"lines {j.pop('start_line', '?')}-{j.pop('end_line', '?')} of {j.pop('total_lines', '?')}"
        head.append(f"{j.pop('filepath')}  ({rng}{', truncated' if j.pop('is_truncated', False) else ''})")
        body.append(j.pop("content"))
    elif "diff" in j:                                                 # edit_file
        head.append(f"{j.pop('filepath', '')}: {j.pop('occurrences', '?')} occurrence(s) replaced, "
                    f"strategy {j.pop('strategy', '?')}{', diff truncated' if j.pop('is_truncated', False) else ''}")
        body.append(j.pop("diff"))
    elif "stdout" in j or "stderr" in j:                              # run_command, run_skill_script
        bits = [f"exit {j.pop('exit_code')}" if "exit_code" in j else None,
                f"{j.pop('skill_name')}/{j.pop('file_path', '')}" if "skill_name" in j else None]
        head.append(" · ".join(b for b in bits if b) or "ok")
        out, err = j.pop("stdout", ""), j.pop("stderr", "")
        body.append(out if out.strip() else "(no stdout)")
        if err.strip():
            body.append("--- stderr ---\n" + err)
    elif "instructions" in j:                                         # load_skill
        head.append(f"skill {j.pop('skill_name', '')}")
        fm = j.pop("frontmatter", None)
        if fm:
            body.append(_block(fm))
        body.append(j.pop("instructions"))

    # whatever is left (write_file, submit_patch, get_status, search tools, details of an error, ...)
    for k, v in j.items():
        if isinstance(v, str) and "\n" not in v and len(v) < 200 or isinstance(v, (int, float, bool)) or v is None:
            head.append(f"{k}: {v}")
        else:
            body.append(f"{k}:\n{_block(v)}")
    parts = ["\n".join(head)] if head else []
    parts += [b.rstrip("\n") for b in body]
    text = "\n\n".join(p for p in parts if p) or "(empty result)"
    if warn:
        text += f"\n[harness: budget_warning] {warn}"
    return text, is_err


def parallel_lanes(snapshot: Path) -> list[dict[str, set[str]]]:
    """From the run's submission_snapshot/agent.yaml: one {child name: names of the agents inside that child}
    per ParallelAgent, children in config order. [] when the snapshot is missing or has no ParallelAgent."""
    import yaml

    class Loader(yaml.SafeLoader):   # agent configs use tags like `instruction: !include x.md`; only names matter here
        pass
    Loader.add_multi_constructor("!", lambda loader, tag, node: None)

    def read(p):
        return yaml.load(p.read_text(), Loader=Loader) or {}

    def load(spec, base):
        if "config_path" in spec:
            p = base / spec["config_path"]
            return read(p), p.parent
        return spec, base

    def names(cfg, base):
        out = {cfg.get("name")}
        for sub in cfg.get("sub_agents") or []:
            out |= names(*load(sub, base))
        return out - {None}

    found = []

    def walk(cfg, base):
        subs = [load(sub, base) for sub in cfg.get("sub_agents") or []]
        if cfg.get("agent_class") == "ParallelAgent":
            found.append({c.get("name"): names(c, b) for c, b in subs})
        for c, b in subs:
            walk(c, b)

    root = snapshot / "agent.yaml"
    if root.exists():
        try:
            walk(read(root), snapshot)
        except (OSError, yaml.YAMLError) as e:
            print(f"warning: {root}: {e}; ParallelAgent lanes not drawn")
            return []
    return found


def convert(trace_path: Path, row: dict, run: str, patch: str | None, test_tail: str | None,
            lanes: list[dict[str, set[str]]] | None = None) -> list[dict]:
    d = json.loads(trace_path.read_text())
    steps = d["steps"]
    task = row.get("instance_id") or trace_path.stem.removeprefix("trace_")
    sid = f"{run}:{task}"
    model = next((s.get("model_name") for s in steps if s.get("model_name")), "unknown")
    tools = sorted({tc["function_name"] for s in steps for tc in s.get("tool_calls") or []})
    out = []

    def emit(ev, ts=None):
        ev["session_id"] = sid
        if ts:
            ev["timestamp"] = iso(ts)
        out.append(ev)

    emit({"type": "system", "subtype": "init", "cwd": "/workspace", "model": model, "tools": tools,
          "pruning": {"mode": "none", "note": "swegemma/ADK resends full history; no pruning"},
          "resends_reasoning": True, "harness": f"swegemma ({d.get('agent', {}).get('name')}, {d.get('schema_version')})",
          "max_tool_calls": None})

    # Sub-agents (AgentTool, e.g. v8's reviewer) are recorded in the same trace through the inherited trace
    # plugin, with their own extra.author, while the coder's call that runs them is still open. They are nested
    # under that call (parent_tool_use_id), and calls/results are matched per author (see scripts/eval/atif_events.py).
    # ParallelAgent sub-agents (v24's attempt_1/attempt_2) are not started by any model call, so the visualizer
    # would show them as one flat, interleaved stream. Instead a synthetic main-agent message dispatches each
    # ParallelAgent's children as parallel Task calls (the visualizer draws a fork with lanes A, B, ...), every
    # event of an agent inside a child (the child itself, or e.g. v24d's attempt_1b inside branch_1) is nested
    # under that child's call, and the call's result (the lane's last reply) is emitted once the lane has finished.
    authors = {(s.get("extra") or {}).get("author") for s in steps if s["source"] == "agent"} - {None, ""}
    lane_of, par_groups = {}, []      # author -> lane (ParallelAgent child); [[lane, ...]] per ParallelAgent
    for group in lanes or []:
        g = [child for child, inside in group.items() if inside & authors - lane_of.keys()]
        for child in g:
            for a in group[child] & authors:
                lane_of.setdefault(a, child)
        if g:
            par_groups.append(g)
    lane_group = {child: g for g in par_groups for child in g}
    lane_id = {child: f"lane_{child}" for child in lane_group}
    lane_last = {}                    # lane -> index of the last step of any agent in it
    for i, s in enumerate(steps):
        a = (s.get("extra") or {}).get("author")
        if s["source"] == "agent" and a in lane_of:
            lane_last[lane_of[a]] = i
    task_text = next((s.get("message", "") for s in steps if s["source"] == "user"), "")

    coder = next((s.get("extra", {}).get("author") for s in steps if s["source"] == "agent"
                  and s.get("extra", {}).get("author") and s["extra"]["author"] not in lane_of), "")
    subagents = {s.get("extra", {}).get("author") for s in steps if s["source"] == "agent"} - {coder, None, ""}
    n_msgs = 0          # messages in the coder's conversation so far (system + user + assistant + tool)
    prev_agent = None   # (msg_id, timestamp, had_tool_calls, author) of the previous agent step
    calls = 0
    pending = {}        # author -> [(tool_call_id, name)] of its calls still waiting for a result
    open_sub = {}       # sub-agent name -> tool_use id of the coder's call that runs it
    lane_state = {}     # lane -> {"msgs", "calls", "last_text", "ts", "done"} once it has started
    forked, closed = set(), set()

    def parent_of(author):
        return open_sub.get(author) if author in subagents else None

    def fork(group, ts):
        """The synthetic main-agent message that starts a ParallelAgent's sub-agents, and each one's prompt."""
        emit({"type": "assistant", "parent_tool_use_id": None, "synthetic": "ADK ParallelAgent dispatch, not a model call",
              "message": {"id": f"msg_fork_{group[0]}", "role": "assistant", "model": "ADK ParallelAgent (no model call)",
                          "content": [{"type": "tool_use", "id": lane_id[c], "name": "Task",
                                       "input": {"subagent_type": c, "description": f"{c} (ParallelAgent sub-agent)",
                                                 "prompt": task_text}} for c in group],
                          "stop_reason": "tool_calls"}}, ts)
        for c in group:
            for a, lane in lane_of.items():
                if lane == c:
                    open_sub[a] = lane_id[c]
            # each lane's conversation starts with what the main conversation held: system prompt + task
            lane_state[c] = {"msgs": n_msgs, "calls": 0, "last_text": None, "ts": ts, "done": False}
            emit({"type": "user", "parent_tool_use_id": lane_id[c],
                  "message": {"role": "user", "content": [{"type": "text", "text": task_text}]}}, ts)
        forked.add(group[0])

    def close_lanes(final=False):
        """Return each finished parallel sub-agent's last reply to the main agent (its Task call's result)."""
        for a, st in list(lane_state.items()):
            busy = any(pending.get(x) for x, lane in lane_of.items() if lane == a)
            if a in closed or not (final or st["done"] and not busy):
                continue
            closed.add(a)
            reply = st["last_text"]
            emit({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": lane_id[a], "is_error": False,
                 "content": f"{a} finished. Last reply: {reply}" if reply else f"{a} finished without a text reply."}]}},
                 st["ts"])

    def emit_result(obs_obj):
        # A batch of N tool calls is written as one agent step holding the first result, then N-1 bare
        # system steps holding the rest; match each result to a pending call of the same author by tool
        # name, else in order.
        nonlocal n_msgs
        oe = obs_obj.get("extra") or {}
        name, who = oe.get("tool_name"), oe.get("author") or coder
        lst = pending.get(who) or next((v for v in pending.values() if v), [])
        idx = next((i for i, (_, n) in enumerate(lst) if n == name), 0) if lst else None
        tc_id = lst.pop(idx)[0] if idx is not None else None
        obs = obs_obj["content"]
        text, is_err = render_observation(obs)
        # content: readable text for the visualizer; raw_content: the exact JSON string the model received
        emit({"type": "user", "parent_tool_use_id": parent_of(who), "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tc_id, "content": text,
             "is_error": is_err, "raw_content": obs}]}}, oe.get("timestamp"))
        if lane_of.get(who) in lane_state:
            st = lane_state[lane_of[who]]
            st["msgs"] += 1
            st["ts"] = oe.get("timestamp") or st["ts"]
        if who not in subagents:
            n_msgs += 1
            if name in subagents:
                open_sub.pop(name, None)

    for i, s in enumerate(steps):
        close_lanes()
        ex = s.get("extra", {})
        et, ts = ex.get("event_type"), ex.get("timestamp")
        if s["source"] == "system" and et == "system_instruction":
            emit({"type": "system", "subtype": "system_prompt", "content": s.get("message", "")}, ts)
            n_msgs += 1
            continue
        if s["source"] == "user":
            emit({"type": "user", "parent_tool_use_id": None,
                  "message": {"role": "user", "content": s.get("message", "")}}, ts)
            n_msgs += 1
            prev_agent = None
            continue
        if s["source"] == "system" and s.get("observation") and not s.get("message") and any(pending.values()):
            emit_result(s["observation"])  # later result of a batched call, or the result of a sub-agent call
            continue
        if s["source"] == "system":  # harness messages sent to the model, e.g. continuation_nudge
            text = s.get("message", "")
            emit({"type": "system", "subtype": "harness", "action": "nudge", "reason": et or "harness",
                  "tool_use_id": None, "text": text}, ts)
            emit({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": text}}, ts)
            n_msgs += 1
            prev_agent = None
            continue

        # agent step. Its tool calls can come from several authors when the converter appended a sub-agent's
        # first call to the coder's still-open step, so it is emitted as one assistant message per author.
        author = ex.get("author") or coder
        tcs = s.get("tool_calls") or []
        groups = []     # [(author, [tool calls])], in order
        for tc in tcs:
            a = (tc.get("extra") or {}).get("author") or author
            if groups and groups[-1][0] == a:
                groups[-1][1].append(tc)
            else:
                groups.append((a, [tc]))
        if not groups or groups[0][0] != author:
            groups.insert(0, (author, []))
        for who, _ in groups:
            if who in lane_of and lane_group[lane_of[who]][0] not in forked:
                fork(lane_group[lane_of[who]], ts)
        for gi, (who, gcalls) in enumerate(groups):
            sub = who in subagents
            lane = lane_state.get(lane_of.get(who))
            first = gi == 0
            same_reply = (first and prev_agent is not None and not prev_agent[2] and prev_agent[1] == ts
                          and prev_agent[3] == who and et in ("text", "final") and "metrics" not in s)
            msg_id = prev_agent[0] if same_reply else f"msg_{s['step_id']:04d}" + ("" if first else f"_{gi}")
            if not same_reply and not sub:
                calls += 1
                m = s.get("metrics") or {}
                if first and m.get("prompt_tokens"):
                    emit({"type": "system", "subtype": "context", "iteration": calls, "messages_sent": n_msgs,
                          "estimated_usage_ratio": round(m["prompt_tokens"] / WINDOW, 4), "window": WINDOW,
                          "prompt_tokens": m["prompt_tokens"], "pruned": []}, ts)
                n_msgs += 1
            if not same_reply and lane is not None:
                lane["calls"] += 1
                m = s.get("metrics") or {}
                if first and m.get("prompt_tokens"):
                    emit({"type": "system", "subtype": "context", "parent_tool_use_id": lane_id[lane_of[who]],
                          "iteration": lane["calls"], "messages_sent": lane["msgs"],
                          "estimated_usage_ratio": round(m["prompt_tokens"] / WINDOW, 4), "window": WINDOW,
                          "prompt_tokens": m["prompt_tokens"], "pruned": []}, ts)
                lane["msgs"] += 1
            if lane is not None:
                lane["ts"] = ts or lane["ts"]
                if first and s.get("message") and et in ("text", "final"):
                    lane["last_text"] = s["message"].strip()
            content = []
            msg = s.get("message") if first else None
            if msg:
                if et == "thinking":
                    content.append({"type": "thinking", "thinking": msg})
                else:
                    content.append({"type": "text", "text": msg})
            for tc in gcalls:
                content.append({"type": "tool_use", "id": tc["tool_call_id"], "name": tc["function_name"],
                                "input": tc.get("arguments") or {}})
            ev = {"type": "assistant", "parent_tool_use_id": parent_of(who),
                  "message": {"id": msg_id, "role": "assistant", "model": model, "content": content,
                              "stop_reason": "tool_calls" if gcalls else "stop"}}
            if not sub:
                ev["iteration"] = calls
            elif lane is not None:
                ev["iteration"] = lane["calls"]
            if sub:
                ev["agent"] = who
            if first and s.get("metrics"):
                m = s["metrics"]
                ev["message"]["usage"] = {"input_tokens": m.get("prompt_tokens"), "output_tokens": m.get("completion_tokens"),
                                          "cache_read_input_tokens": m.get("cached_tokens")}
            if content:
                emit(ev, ts)
            if gcalls:
                pending[who] = [(tc["tool_call_id"], tc["function_name"]) for tc in gcalls]
            for tc in gcalls:
                if not sub and tc["function_name"] in subagents:
                    # the sub-agent's prompt, nested under the call that runs it
                    open_sub[tc["function_name"]] = tc["tool_call_id"]
                    req = tc.get("arguments") or {}
                    emit({"type": "user", "parent_tool_use_id": tc["tool_call_id"], "message": {"role": "user",
                          "content": [{"type": "text", "text": req.get("request") or json.dumps(req)}]}}, ts)
            prev_agent = (msg_id, ts, bool(gcalls), who)
        if s.get("observation") and tcs:
            emit_result(s["observation"])
        for lane, last in lane_last.items():
            if last == i and lane in lane_state:
                lane_state[lane]["done"] = True
    close_lanes(final=True)

    last_ts = next((s.get("extra", {}).get("timestamp") for s in reversed(steps) if s.get("extra", {}).get("timestamp")), None)
    err = row.get("error")
    if err:
        if "ContextWindowExceeded" in err:
            mt = re.search(r"requested (\d+) output tokens and your prompt contains at least (\d+) input tokens", err)
            text = (f"vLLM rejected the next request: prompt {mt.group(2)} + max_output_tokens {mt.group(1)} > {WINDOW}. "
                    "LiteLLM retried 5 times, then the agent run ended." if mt else err[:600])
            # system/context_overflow in the visualizer means "retried with a smaller window"; here it is fatal
            emit({"type": "system", "subtype": "harness", "action": "context overflow: run ended", "tool_use_id": None,
                  "text": text, "error": err[:2000]}, last_ts)
        else:
            emit({"type": "system", "subtype": "harness", "action": "run ended: error", "tool_use_id": None, "text": err[:2000]}, last_ts)

    resolved = bool(row.get("resolved"))
    verdict = (f"Hidden tests {'PASSED' if resolved else 'FAILED'} (pytest exit {row.get('test_exit_code')}), "
               f"patch {row.get('agent_patch_size', 0)} bytes, {row.get('tool_calls')} tool calls, "
               f"{row.get('duration_seconds')} s.")
    if patch:
        verdict += "\n\nPatch graded:\n" + patch[:6000]
    if test_tail and not resolved:
        verdict += "\n\nTest output (tail):\n" + test_tail
    emit({"type": "system", "subtype": "harness", "action": f"hidden tests: {'PASSED' if resolved else 'FAILED'}",
          "tool_use_id": None, "text": verdict}, last_ts)

    fm = d.get("final_metrics", {})
    emit({"type": "result", "subtype": "success" if resolved else "error_unresolved", "is_error": not resolved,
          "result": ("RESOLVED: " if resolved else "NOT RESOLVED: ") + verdict.split("\n")[0]
          + (f" Error: {err[:300]}" if err else ""),
          "stop_reason": "resolved" if resolved else "unresolved", "num_turns": row.get("total_llm_calls"),
          "duration_ms": int((row.get("duration_seconds") or 0) * 1000),
          "usage": {"input_tokens": fm.get("total_prompt_tokens"), "output_tokens": fm.get("total_completion_tokens")}},
         last_ts)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, default=Path("viz"))
    args = ap.parse_args()
    runs = args.results or sorted(p.parent for p in Path("results").glob("*/traces") if p.is_dir())
    n = 0
    for res in runs:
        run = res.name
        out = args.out / run
        out.mkdir(parents=True, exist_ok=True)
        for old in [*out.glob("*.jsonl"), *args.out.glob(f"{run}__*.jsonl")]:  # also the old flat layout
            old.unlink()
        rows = {}
        snap = res / "submission_snapshot"
        if not snap.is_dir():
            # older runs and zip smokes have no snapshot: use the submission the run name starts with
            # (results/v15_e4b_fixed129 -> submissions/v15_e4b), which may have changed since the run
            subs = [p for p in Path("submissions").glob("*/agent.yaml")
                    if run == p.parent.name or run.startswith(p.parent.name + "_")
                    or run.startswith("zip_") and run[4:].startswith(p.parent.name + "_")]
            snap = max((p.parent for p in subs), key=lambda p: len(p.name), default=snap)
        lanes = parallel_lanes(snap)
        if lanes and snap.name != "submission_snapshot":
            print(f"{run}: no submission_snapshot, ParallelAgent lanes taken from {snap}")
        if (res / "task_results.jsonl").exists():
            for line in (res / "task_results.jsonl").read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    rows[r["instance_id"]] = r
        for tp in sorted((res / "traces").glob("trace_*.json")):
            task = tp.stem.removeprefix("trace_")
            row = rows.get(task, {"instance_id": task})
            pp, tt = res / "patches" / f"{task}.patch", res / "test_outputs" / f"{task}.log"
            patch = pp.read_text(errors="replace") if pp.exists() else None
            tail = "\n".join(tt.read_text(errors="replace").splitlines()[-40:]) if tt.exists() else None
            events = convert(tp, row, run, patch, tail, lanes)
            tag = "PASS" if row.get("resolved") else "FAIL"
            (out / f"{task}__{tag}.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events))
            n += 1
    print(f"wrote {n} traces from {len(runs)} runs to {args.out}/<run>/")


if __name__ == "__main__":
    main()
