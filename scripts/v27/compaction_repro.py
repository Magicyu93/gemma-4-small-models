#!/usr/bin/env python3
"""Model-free reproduction of the Kaggle compaction crash (31B, v24i5: "No function call event found for function
responses ids" -> "unhandled errors in a TaskGroup").

Two parallel LlmAgents with a fake model and a fake tool, the host notebook's compaction settings
(compaction_interval=15, overlap_size=2, token_threshold=14336, event_retention_size=5), random latencies.
Usage: .venv/bin/python -B scripts/v27/compaction_repro.py [trials] [include=none|default] [attempts=2] [k=v ...]
  llm=0.05   mean model latency (s)        tool=0.02  mean tool latency (s)      summ=0.2  summariser latency (s)
  grow=1200  prompt tokens added per step  steps=30   steps per attempt     tail=8    15% of model calls take 8x longer
"""
import asyncio, random, sys, time, logging, collections
from typing import AsyncGenerator

from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from google.adk.apps.app import App
from google.adk.apps._configs import EventsCompactionConfig
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

logging.disable(logging.CRITICAL)
opt = {"llm": 0.05, "tool": 0.02, "summ": 0.2, "grow": 1200, "steps": 30}
args = [a for a in sys.argv[1:] if "=" not in a]
for a in sys.argv[1:]:
    if "=" in a:
        k, v = a.split("=", 1)
        opt[k] = v if k == "include" else float(v)
TRIALS = int(args[0]) if args else 50
INCLUDE = opt.get("include", "none")
N_ATT = int(opt.get("attempts", 2))
STATS = collections.Counter()


class FakeLlm(BaseLlm):
    """Answers with one tool call per step and reports a prompt size that grows with the request's contents."""
    model: str = "fake"

    async def generate_content_async(self, llm_request: LlmRequest, stream: bool = False) -> AsyncGenerator[LlmResponse, None]:
        tools = bool(llm_request.config and llm_request.config.tools)
        n_parts = sum(len(c.parts or []) for c in llm_request.contents)
        if not tools:                                           # the compaction summariser
            STATS["summaries"] += 1
            await asyncio.sleep(random.uniform(0.5, 1.5) * opt["summ"])
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="summary of earlier work")]),
                              usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=500))
            return
        slow = opt.get("tail", 0) and random.random() < 0.15       # tail=N: 15% of model calls take N times longer (long thinking)
        await asyncio.sleep(random.uniform(0.3, 1.7) * opt["llm"] * (opt["tail"] if slow else 1))
        calls = sum(1 for c in llm_request.contents for p in (c.parts or []) if p.function_call)
        prompt = 1500 + int(opt["grow"]) * calls
        STATS["max_prompt"] = max(STATS["max_prompt"], prompt)
        usage = types.GenerateContentResponseUsageMetadata(prompt_token_count=prompt)
        STATS["steps"] += 1
        self_steps = STATS["steps"]
        if random.random() < 1.0 / opt["steps"]:
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="DONE")]), usage_metadata=usage)
            return
        fc = types.FunctionCall(name="run_command", args={"command": "view %d" % self_steps},
                                id="call-%d-%d" % (self_steps, random.randrange(10 ** 9)))
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=fc)]), usage_metadata=usage)


async def run_command(command: str) -> dict:
    """Runs a shell command."""
    await asyncio.sleep(random.uniform(0.2, 1.8) * opt["tool"])
    return {"status": "ok", "stdout": "x" * 200}


def build():
    kw = {} if INCLUDE == "default" else {"include_contents": "none"}
    atts = [LlmAgent(name="attempt_%d" % (i + 1), model=FakeLlm(), instruction="fix the bug", tools=[run_command], **kw)
            for i in range(N_ATT)]
    par = ParallelAgent(name="attempts", sub_agents=atts) if N_ATT > 1 else atts[0]
    picker = LlmAgent(name="picker", model=FakeLlm(), instruction="pick", tools=[run_command], **kw)
    return SequentialAgent(name="swe_agent", sub_agents=[par, picker])


async def one():
    ss = InMemorySessionService()
    session = await ss.create_session(app_name="swegemma_eval", user_id="u")
    cfg = None
    if opt.get("compact", 1):
        cfg = EventsCompactionConfig(compaction_interval=15, overlap_size=2, token_threshold=14336, event_retention_size=5)
    app = App(name="swegemma_eval", root_agent=build(), events_compaction_config=cfg)
    runner = Runner(app=app, session_service=ss)
    msg = types.Content(role="user", parts=[types.Part(text="task")])
    try:
        async with asyncio.timeout(300):
            async for _ in runner.run_async(user_id="u", session_id=session.id, new_message=msg):
                pass
        return "ok"
    except BaseException as exc:                                # ExceptionGroup from the ParallelAgent's TaskGroup
        subs = getattr(exc, "exceptions", None) or [exc]
        if opt.get("dump") and not STATS["dumped"] and any("No function call" in str(e) for e in subs):
            STATS["dumped"] = 1
            print("crash:", "; ".join(str(e)[:120] for e in subs))
            evs = (await ss.get_session(app_name="swegemma_eval", user_id="u", session_id=session.id)).events
            t0 = evs[0].timestamp
            for n, e in enumerate(evs[-int(opt["dump"]):]):
                c = e.actions.compaction if e.actions else None
                what = ("COMPACTION range %.3f-%.3f" % (c.start_timestamp - t0, c.end_timestamp - t0)) if c else \
                    " ".join(["call " + f.id for f in e.get_function_calls()] + ["resp " + f.id for f in e.get_function_responses()]) or "text"
                print("  %3d ts=%.3f %-10s branch=%-22s %s" % (len(evs) - int(opt["dump"]) + n, e.timestamp - t0, e.author, e.branch, what))
        return "; ".join("%s: %s" % (type(e).__name__, str(e)[:70]) for e in subs)


async def main():
    out = collections.Counter()
    t0 = time.time()
    for i in range(TRIALS):
        random.seed(i)
        r = await one()
        out["ok" if r == "ok" else "crash"] += 1
        if r != "ok":
            out["kind: " + r.split(":")[0] + ": " + r.split(":", 1)[1].strip()[:44]] += 1
    print("include_contents=%s attempts=%d %s" % (INCLUDE, N_ATT, {k: v for k, v in opt.items() if k not in ("include", "attempts")}))
    print("  trials %d: ok %d, crashed %d (%.0f%%) | summaries %d, model steps %d, largest prompt %d | %.0f s"
          % (TRIALS, out["ok"], out["crash"], 100.0 * out["crash"] / TRIALS, STATS["summaries"], STATS["steps"], STATS["max_prompt"], time.time() - t0))
    for k, v in out.items():
        if k.startswith("kind"):
            print("   ", v, k)

asyncio.run(main())
