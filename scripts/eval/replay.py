#!/usr/bin/env python3
"""Offline replay of one decision of the coder: rebuild the conversation of a real trace up to a chosen point and ask
the model for its next response under changed conditions (sampling, prompt, an edited tool result). No sandbox and no
eval run: about 10 s per decision, so a few hundred decisions take minutes.

Why: a full run costs ~3 h and its score moves ~6 points by chance. A decision replayed from real contexts measures a
mechanism directly (e.g. "after a failed edit_file, does the model send the same edit again?").

Faithfulness: checked 2026-11-24 on "first response of the coder" (the real run and the replay both gave 0 of 11 for
running the statement's example). The history is rebuilt the way ADK + LiteLLM send it for a sub-agent that keeps no
thoughts: system = the coder prompt, user = the task, user = "For context:" lines for the other agents' events, then
the coder's own calls as assistant tool_calls with their results as tool messages; nudges are user messages.

Library use:
    import replay
    msgs = replay.messages(run, task, upto=event)       # history up to and including `event`'s result
    resp = replay.ask(msgs, temperature=0.2)             # {"calls": [(name, args)], "text": str, "usage": {...}}
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

P = Path(__file__).resolve().parents[2]
MODEL = "gemma-4-e4b-it-qat-w4a16-ct"


def fn(name, desc, props, req=None, types=None):
    types = types or {}
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": {k: {"type": types.get(k, "string")} for k in props},
        "required": props if req is None else req}}}


TOOLS = [
    fn("run_command", "Run a shell command in the repository workspace and return its output.", ["command"]),
    fn("edit_file", "Replace a contiguous block of text in an existing file.\n\nMore token-efficient than write_file "
       "for targeted changes. Provide 2-4 lines of unique surrounding context in old_string to ensure an unambiguous "
       "match.", ["filepath", "old_string", "new_string", "allow_multiple"], ["filepath", "old_string", "new_string"],
       {"allow_multiple": "boolean"}),
    fn("submit_patch", "Capture the current working tree modifications as the agent's submission. The agent can "
       "submit multiple times; only the final submission is evaluated.", []),
    fn("get_status", "Check active budget details (time, tool calls) and active patch details.", []),
    fn("list_skills", "Lists all available skills with their names and descriptions.", []),
    fn("load_skill", "Loads the SKILL.md instructions for a given skill.", ["skill_name"]),
    fn("load_skill_resource", "Loads a resource file from within a skill.", ["skill_name", "file_path"]),
    fn("run_skill_script", "Executes a script from a skill's scripts/ directory.", ["skill_name", "file_path"]),
]


_STATEMENTS = None


def fill(system: str, task: str, note: str = "") -> str:
    """A prompt with the state variables a submission's instruction can use, filled in for one task."""
    global _STATEMENTS
    if _STATEMENTS is None:
        _STATEMENTS = {json.loads(l)["instance_id"]: json.loads(l)["problem_statement"]
                       for l in open(P / "competition_data/tasks.jsonl")}
    return system.replace("{problem_description}", _STATEMENTS.get(task, "")).replace("{last_note?}", note)


def system_prompt(run: str | Path, agent: str = "coder") -> str:
    return (P / "results" / run / "submission_snapshot" / "sub_agents" / f"{agent}.md").read_text()


def messages(run, task, events, upto, agent="coder", system=None, edit_result=None, other_result=None):
    """Chat messages for `agent`'s next response after event `upto` (any event; for a call, its result is the last
    message). edit_result(event, content) -> content changes what one of the agent's own tools answered;
    other_result(event, content) -> content does the same for another agent's tool result (shown as context)."""
    msgs = [{"role": "system", "content": system if system is not None else system_prompt(run, agent)}]
    n = 0
    for e in events:
        if e.kind == "task":
            msgs.append({"role": "user", "content": e.content})
        elif e.kind == "nudge":
            msgs.append({"role": "user", "content": e.content})
        elif e.author != agent:
            if e.kind == "call":
                ctx = "For context:\n[%s] called tool `%s` with parameters: %s" % (e.author, e.tool, json.dumps(e.args))
            elif e.kind == "result":
                content = other_result(e, e.content) if other_result is not None else e.content
                ctx = "For context:\n[%s] `%s` tool returned result: %s" % (e.author, e.tool, content)
            elif e.kind in ("final", "text") and e.content:
                ctx = "For context:\n[%s] said: %s" % (e.author, e.content)
            else:
                continue
            if msgs[-1]["role"] == "user" and msgs[-1]["content"].startswith("For context:"):
                msgs[-1]["content"] += "\n\n" + ctx
            else:
                msgs.append({"role": "user", "content": ctx})
        elif e.kind == "call":
            if e.peer is None:
                continue
            n += 1
            cid = "call_%d" % n
            content = e.peer.content
            if edit_result is not None:
                content = edit_result(e, content)
            msgs.append({"role": "assistant", "content": None, "tool_calls": [
                {"id": cid, "type": "function", "function": {"name": e.tool, "arguments": json.dumps(e.args)}}]})
            msgs.append({"role": "tool", "tool_call_id": cid, "content": content})
        elif e.kind in ("final", "text") and e.content:
            msgs.append({"role": "assistant", "content": e.content})
        if e is upto:
            break
    return msgs


def ask(msgs, port=8001, temperature=0.2, top_p=0.95, thinking=2048, max_tokens=5120, extra=None, timeout=600):
    body = {"model": MODEL, "temperature": temperature, "top_p": top_p, "max_tokens": max_tokens, "messages": msgs,
            "tools": TOOLS, "chat_template_kwargs": {"enable_thinking": thinking > 0}}
    if thinking:
        body["thinking_token_budget"] = thinking
    body.update(extra or {})
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % port, json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    try:
        j = json.load(urllib.request.urlopen(req, timeout=timeout))
    except Exception as exc:  # context overflow, server error
        detail = exc.read().decode()[:200] if hasattr(exc, "read") else str(exc)[:200]
        return {"err": detail, "calls": [], "text": ""}
    m = j["choices"][0]["message"]
    calls = []
    for c in m.get("tool_calls") or []:
        try:
            a = json.loads(c["function"]["arguments"])
        except Exception:
            a = {"raw": str(c["function"]["arguments"])}
        calls.append((c["function"]["name"], a if isinstance(a, dict) else {"raw": a}))
    return {"calls": calls, "text": (m.get("content") or "").strip(), "usage": j.get("usage", {}),
            "finish": j["choices"][0].get("finish_reason")}
