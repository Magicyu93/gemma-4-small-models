#!/usr/bin/env python
"""OpenAI-compatible proxy: local swegemma harness -> Google Gemini API (hosted Gemma 4), for smoke-testing
submissions whose model does not fit on local GPUs (31B).

The harness sends model "gemma-4-31b-it-qat-w4a16-ct" to OPENAI_BASE_URL; this proxy
  * renames it to the hosted model (gemma-4-31b-it: not the QAT checkpoint the scorer serves, so behaviour is
    close, not identical),
  * adds the GEMINI_API_KEY,
  * moves "<thought>...</thought>" out of content into reasoning_content (what vLLM's gemma4 reasoning parser does),
  * drops vLLM-only request fields that Google rejects,
  * always calls Google non-streaming and, if the client asked for a stream, replays the reply as SSE chunks,
  * retries 429/5xx with backoff.
Request keys and errors go to stderr.

usage: GEMINI_API_KEY=... .venv/bin/python scripts/gemini_proxy.py [--port 8031] [--model gemma-4-31b-it]
then:  OPENAI_BASE_URL=http://127.0.0.1:8031/v1 swegemma eval ...
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time

import httpx
from aiohttp import web

UPSTREAM = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
VLLM_ONLY = {"chat_template_kwargs", "skip_special_tokens", "include_stop_str_in_output", "top_k", "min_p",
             "repetition_penalty", "thinking_token_budget", "stream_options", "parallel_tool_calls"}
THOUGHT = re.compile(r"<thought>(.*?)</thought>\s*", re.S)

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8031)
ap.add_argument("--model", default="gemma-4-31b-it")
ap.add_argument("--alias", default="gemma-4-31b-it-qat-w4a16-ct")
ap.add_argument("--log", help="append one JSON line per request: upstream latency of the successful attempt, "
                "quota/retry wait, token usage (thinking = total - prompt - completion)")
args = ap.parse_args()
KEY = os.environ["GEMINI_API_KEY"]
client = httpx.AsyncClient(timeout=httpx.Timeout(600.0))
seen_keys = set()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


async def models(_):
    return web.json_response({"object": "list", "data": [
        {"id": a, "object": "model", "owned_by": "proxy"} for a in (args.alias, f"google/{args.alias}")]})


def fix_reply(data):
    for ch in data.get("choices", []):
        msg = ch.get("message") or {}
        content = msg.get("content") or ""
        thoughts = THOUGHT.findall(content)
        if thoughts:
            msg["reasoning_content"] = "\n".join(t.strip() for t in thoughts)
            msg["content"] = THOUGHT.sub("", content).strip() or None
        msg.pop("extra_content", None)
        for tc in msg.get("tool_calls") or []:
            tc.pop("extra_content", None)
    data["model"] = args.alias
    return data


def as_sse(data):
    """One chunk carrying the whole message, then the finish chunk and [DONE]."""
    out = []
    base = {k: data.get(k) for k in ("id", "created")} | {"object": "chat.completion.chunk", "model": args.alias}
    for ch in data.get("choices", []):
        msg = ch.get("message") or {}
        delta = {"role": "assistant"}
        for k in ("content", "reasoning_content"):
            if msg.get(k):
                delta[k] = msg[k]
        if msg.get("tool_calls"):
            delta["tool_calls"] = [dict(tc, index=i) for i, tc in enumerate(msg["tool_calls"])]
        out.append(base | {"choices": [{"index": ch.get("index", 0), "delta": delta, "finish_reason": None}]})
        out.append(base | {"choices": [{"index": ch.get("index", 0), "delta": {},
                                        "finish_reason": ch.get("finish_reason")}]})
    out.append(base | {"choices": [], "usage": data.get("usage")})
    return "".join(f"data: {json.dumps(c)}\n\n" for c in out) + "data: [DONE]\n\n"


async def chat(request):
    body = await request.json()
    new = set(body) - seen_keys
    if new:
        seen_keys.update(new)
        log("new request keys:", sorted(new))
    stream = bool(body.pop("stream", False))
    for k in VLLM_ONLY & set(body):
        body.pop(k)
    body["model"] = args.model
    for m in body.get("messages", []):  # Google rejects reasoning fields sent back in history
        m.pop("reasoning_content", None)
        m.pop("reasoning", None)
    t_start, waited = time.time(), 0.0
    for attempt in range(15):  # gemma-4-31b input quota is 16k tokens/min, even on paid tier 2
        t0 = time.time()
        r = await client.post(UPSTREAM, json=body, headers={"Authorization": f"Bearer {KEY}"})
        latency = time.time() - t0
        if r.status_code == 429 or r.status_code >= 500:
            wait = min(60, 5 * 2 ** attempt)
            log(f"upstream {r.status_code}, retry in {wait}s")
            await asyncio.sleep(wait)
            waited += latency + wait
            continue
        break
    if args.log:
        u = (r.json().get("usage") or {}) if r.status_code == 200 else {}
        rec = {"t": round(t_start, 3), "model": args.model, "status": r.status_code, "attempts": attempt + 1,
               "latency_s": round(latency, 3), "wait_s": round(waited, 2), "n_messages": len(body.get("messages", [])),
               "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
               "thinking_tokens": (u.get("total_tokens") or 0) - (u.get("prompt_tokens") or 0)
               - (u.get("completion_tokens") or 0) if u else None}
        with open(args.log, "a") as f:
            f.write(json.dumps(rec) + "\n")
    if r.status_code != 200:
        log(f"upstream {r.status_code}: {r.text[:500]}")
        return web.Response(status=r.status_code, text=r.text, content_type="application/json")
    data = fix_reply(r.json())
    if stream:
        return web.Response(text=as_sse(data), content_type="text/event-stream")
    return web.json_response(data)


app = web.Application(client_max_size=64 * 1024 * 1024)
app.router.add_get("/v1/models", models)
app.router.add_post("/v1/chat/completions", chat)
log(f"proxy :{args.port} {args.alias} -> {args.model}")
web.run_app(app, host="127.0.0.1", port=args.port, print=None)
