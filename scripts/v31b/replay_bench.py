#!/usr/bin/env python3
"""Per-call speed/length benchmark: identical real agent contexts -> hosted Gemma 4 models on Google's Gemini API.

Contexts are rebuilt (scripts/eval/replay.py) from E4B v16_a4 traces: for each sampled task, the conversation up to
an early and a mid decision. Every context is sent unchanged to each model (A4 sampling: temperature 0.2, top_p 0.95,
max_tokens 5120). Per call we record wall latency of the successful attempt only (429 quota waits excluded), prompt /
completion / thinking tokens, and E4B's own response usage at the same decision (from the trace).

Thinking on the API: Gemma 4 on the Gemini API thinks by default and rejects a thinking budget (400 "Thinking budget
is not supported for this model"), so thinking here is uncapped; the Kaggle scorer caps it at thinking_budget (2048).

usage: GEMINI_API_KEY=... .venv/bin/python scripts/v31b/replay_bench.py OUT.jsonl [--tasks 20] [--models m1,m2]
"""
import json, os, random, sys, threading, time
from pathlib import Path
import httpx

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

RUN = "v16_a4_e4b_fixed129"
SYSMD = (P / "zips/v16_a4_31b/src/system.md").read_text()
URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
out = Path(sys.argv[1])
ntask = int(sys.argv[sys.argv.index("--tasks") + 1]) if "--tasks" in sys.argv else 20
models = (sys.argv[sys.argv.index("--models") + 1] if "--models" in sys.argv else "gemma-4-31b-it,gemma-4-26b-a4b-it").split(",")
KEY = os.environ["GEMINI_API_KEY"]


def contexts():
    valid = [l.strip() for l in open(P / "task_lists/gradeable_correct_deps.txt") if l.strip()]
    random.Random(7).shuffle(valid)
    ctxs = []
    for t in valid:
        if len(ctxs) >= 2 * ntask:
            break
        f = P / "results" / RUN / "traces" / f"trace_{t}.json"
        if not f.exists():
            continue
        ev = A.load(f)
        calls = [e for e in ev if e.kind == "call" and e.author == "swe_agent"]
        paired = [e for e in calls if e.peer is not None]
        if len(paired) < 8:
            continue
        for depth in (2, min(len(paired) - 2, 12)):
            upto = paired[depth]
            nxt = calls[calls.index(upto) + 1] if calls.index(upto) + 1 < len(calls) else None
            msgs = RP.messages(RUN, t, ev, upto.peer, agent="swe_agent", system=RP.fill(SYSMD, t))
            u = (nxt.usage if nxt is not None else None) or {}
            ctxs.append({"task": t, "depth": depth, "msgs": msgs, "e4b_usage": u,
                         "e4b_next": nxt.tool if nxt is not None else None})
    return ctxs


lock = threading.Lock()


def call(model, c):
    body = {"model": model, "temperature": 0.2, "top_p": 0.95, "max_tokens": 5120, "messages": c["msgs"],
            "tools": RP.TOOLS}
    waited = 0.0
    for attempt in range(20):
        t0 = time.time()
        try:
            r = httpx.post(URL, json=body, headers={"Authorization": "Bearer " + KEY}, timeout=600)
        except httpx.HTTPError as exc:
            r, err = None, str(exc)
        lat = time.time() - t0
        if r is not None and r.status_code == 200:
            break
        if r is not None and r.status_code not in (429, 500, 502, 503, 504):
            return {"model": model, "err": f"{r.status_code} {r.text[:200]}"}
        w = min(60, 5 * 2 ** min(attempt, 4))
        waited += lat + w
        time.sleep(w)
    else:
        return {"model": model, "err": "retries exhausted"}
    j = r.json()
    m = j["choices"][0]["message"]
    content = m.get("content") or ""
    u = j.get("usage") or {}
    think = (u.get("total_tokens") or 0) - (u.get("prompt_tokens") or 0) - (u.get("completion_tokens") or 0)
    return {"model": model, "latency_s": round(lat, 2), "quota_wait_s": round(waited, 1), "attempts": attempt + 1,
            "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
            "thinking_tokens": think, "thought_chars": len(content.split("</thought>")[0]) if "<thought>" in content else 0,
            "finish": j["choices"][0].get("finish_reason"),
            "calls": [tc["function"]["name"] for tc in m.get("tool_calls") or []]}


def worker(model, ctxs):
    for i, c in enumerate(ctxs):
        r = call(model, c)
        r.update(task=c["task"], depth=c["depth"], e4b_usage=c["e4b_usage"], e4b_next=c["e4b_next"])
        with lock, out.open("a") as f:
            f.write(json.dumps(r) + "\n")
        print(time.strftime("%H:%M:%S"), model, i + 1, len(ctxs), r.get("latency_s"), r.get("thinking_tokens"),
              r.get("completion_tokens"), r.get("err", ""), flush=True)


ctxs = contexts()
done = set()
if out.exists():
    for l in out.open():
        d = json.loads(l)
        if "err" not in d:
            done.add((d["model"], d["task"], d["depth"]))
print(len(ctxs), "contexts;", len(done), "already done", flush=True)
ths = [threading.Thread(target=worker, args=(m, [c for c in ctxs if (m, c["task"], c["depth"]) not in done]))
       for m in models]
for t in ths:
    t.start()
for t in ths:
    t.join()
