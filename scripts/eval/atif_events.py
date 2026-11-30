"""Flatten a swegemma ATIF trace (results/<run>/traces/trace_<task>.json) into a flat, chronological list of
events, each with its author, and pair every tool result with its call.

Why not use ATIF steps directly: adk_eval_core's converter (tracing/atif_converter.py) groups entries into
steps by position, not by agent. A tool call is appended to the previous step whenever that step is an agent
step still waiting for its result, and a result that finds no such step becomes a bare system step. With
parallel calls (one step holds the first result, the rest are bare system steps), or with an AgentTool
sub-agent (its events are recorded through the inherited trace plugin while the parent's call is still open),
step boundaries do not match calls and results. Every call and result carries `extra.author`, so pairing is
done per author: a result goes to the earliest open call with the same author and tool name.

Token usage: the trace attaches a model response's usage to the first entry recorded from it. With thoughts
kept (include_thoughts: true) that is the thinking step (step `metrics`); without, it is the tool call
(`tool_calls[i].extra.usage`). Events from one model response share `resp` (same author and timestamp).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

MODEL_KINDS = ("thinking", "text", "final", "call")


@dataclass(eq=False)
class Event:
    kind: str                 # system | task | nudge | thinking | text | final | call | result | other
    author: str               # swe_agent, reviewer, harness, ... ('' when the trace has none)
    ts: float                 # unix time
    t: float = 0.0            # seconds since the task prompt
    tool: str = ""            # call/result: tool name
    args: dict = field(default_factory=dict)  # call: arguments
    content: str = ""         # message text, or the result string exactly as the model received it
    peer: "Event | None" = None   # call <-> result
    resp: int = -1            # model response index (thinking/text/final/call of one model output)
    usage: dict | None = None  # token usage of the model response, on its first event
    step_id: int = 0
    event_type: str = ""      # raw extra.event_type for system/other events

    @property
    def command(self) -> str:
        return str(self.args.get("command", "")) if self.kind == "call" else ""

    def result_json(self) -> dict:
        """The result parsed as JSON ({} when it is not a JSON object)."""
        try:
            j = json.loads(self.content)
            return j if isinstance(j, dict) else {}
        except Exception:
            return {}

    @property
    def is_error(self) -> bool:
        j = self.result_json()
        return bool(j) and (j.get("status") == "error" or "error_type" in j or "error_message" in j)


def _content(c) -> str:
    return c if isinstance(c, str) else json.dumps(c)


def load(trace_path: str | Path) -> list[Event]:
    d = json.loads(Path(trace_path).read_text())
    events: list[Event] = []
    for s in d.get("steps", []):
        ex = s.get("extra") or {}
        et = ex.get("event_type") or ""
        author = ex.get("author") or ""
        ts = ex.get("timestamp") or 0.0
        first = len(events)
        if et == "system_instruction":
            events.append(Event("system", author, ts, content=s.get("message") or "", step_id=s["step_id"], event_type=et))
        elif et == "task_prompt":
            events.append(Event("task", author, ts, content=s.get("message") or "", step_id=s["step_id"], event_type=et))
        elif et == "continuation_nudge":
            events.append(Event("nudge", author, ts, content=s.get("message") or "", step_id=s["step_id"], event_type=et))
        elif et in ("thinking", "text", "final"):
            events.append(Event(et, author, ts, content=s.get("message") or "", step_id=s["step_id"], event_type=et))
        elif s.get("message") and s.get("source") == "system":
            events.append(Event("other", author, ts, content=s.get("message") or "", step_id=s["step_id"], event_type=et))

        tc_usage = False
        for tc in s.get("tool_calls") or []:
            te = tc.get("extra") or {}
            ev = Event("call", te.get("author") or author, te.get("timestamp") or ts, tool=tc.get("function_name", ""),
                       args=tc.get("arguments") or {}, step_id=s["step_id"])
            if te.get("usage"):
                ev.usage, tc_usage = dict(te["usage"]), True
            events.append(ev)
        if s.get("metrics") and not tc_usage and len(events) > first:
            events[first].usage = dict(s["metrics"])

        o = s.get("observation")
        if o:
            oe = o.get("extra") or {}
            events.append(Event("result", oe.get("author") or author, oe.get("timestamp") or ts,
                                tool=oe.get("tool_name", ""), content=_content(o.get("content")), step_id=s["step_id"]))

    # time base: the task prompt
    t0 = next((e.ts for e in events if e.kind == "task" and e.ts), None) or next((e.ts for e in events if e.ts), 0.0)
    for e in events:
        e.t = (e.ts - t0) if e.ts else 0.0

    # model responses: consecutive model events with the same author and timestamp
    resp, key = -1, None
    for e in events:
        if e.kind in MODEL_KINDS:
            k = (e.author, round(e.ts, 3))
            if k != key:
                resp, key = resp + 1, k
            e.resp = resp
        elif e.kind in ("nudge", "task"):
            key = None
    # usage recorded on a later event of the same response (rare) -> move it to the first
    first_of: dict[int, Event] = {}
    for e in events:
        if e.resp >= 0:
            first_of.setdefault(e.resp, e)
            if e.usage and first_of[e.resp] is not e and not first_of[e.resp].usage:
                first_of[e.resp].usage, e.usage = e.usage, None

    # pair results with calls: same author and tool first, then same tool, then any open call
    open_calls: list[Event] = []
    for e in events:
        if e.kind == "call":
            open_calls.append(e)
        elif e.kind == "result":
            for match in (lambda c: c.author == e.author and c.tool == e.tool,
                          lambda c: c.tool == e.tool,
                          lambda c: True):
                c = next((c for c in open_calls if match(c)), None)
                if c is not None:
                    open_calls.remove(c)
                    c.peer, e.peer = e, c
                    break
    return events


def responses(events: list[Event]) -> dict[int, list[Event]]:
    out: dict[int, list[Event]] = {}
    for e in events:
        if e.resp >= 0:
            out.setdefault(e.resp, []).append(e)
    return out


def prompt_tokens(resp_events: list[Event]) -> int | None:
    for e in resp_events:
        if e.usage and e.usage.get("prompt_tokens") is not None:
            return int(e.usage["prompt_tokens"])
    return None
