#!/usr/bin/env python3
"""Per-task time split of a swegemma run from its ATIF traces: LLM time (previous event -> next model response) vs
tool time (call -> result), plus tokens per model response (prompt, completion, thinking = total - prompt - completion).

usage: trace_timing.py RESULTS_DIR [RESULTS_DIR ...] [--tasks FILE] [--json OUT]
Prints one summary line per run; --json writes per-task rows.
"""
import json, statistics as S, sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

args = [a for a in sys.argv[1:]]
tasks = None
if "--tasks" in args:
    i = args.index("--tasks"); tasks = {l.strip() for l in open(args[i + 1]) if l.strip()}; del args[i:i + 2]
jout = None
if "--json" in args:
    i = args.index("--json"); jout = args[i + 1]; del args[i:i + 2]


def task_rows(run):
    res = {json.loads(l)["instance_id"]: json.loads(l) for l in open(Path(run) / "task_results.jsonl")}
    for f in sorted((Path(run) / "traces").glob("trace_*.json")):
        t = f.stem[len("trace_"):]
        if tasks and t not in tasks:
            continue
        ev = A.load(f)
        llm = tool = 0.0
        n = pt = ct = th = 0
        last = None
        resp_seen = set()
        for e in ev:
            if e.kind in ("call", "text", "final", "thinking") and e.usage:
                key = (e.author, e.ts)
                if key not in resp_seen:
                    resp_seen.add(key)
                    n += 1
                    u = e.usage
                    pt += u.get("prompt_tokens") or 0
                    ct += u.get("completion_tokens") or 0
                    th += max(0, (u.get("total_tokens") or 0) - (u.get("prompt_tokens") or 0) - (u.get("completion_tokens") or 0))
                    if last is not None:
                        llm += max(0.0, e.ts - last)
            if e.kind == "result" and e.peer is not None:
                tool += max(0.0, e.ts - e.peer.ts)
            if e.ts:
                last = e.ts
        r = res.get(t, {})
        yield {"task": t, "resolved": r.get("resolved"), "duration_s": r.get("duration_seconds"), "llm_calls": n,
               "llm_s": round(llm, 1), "tool_s": round(tool, 1), "prompt_tok": pt, "completion_tok": ct,
               "thinking_tok": th}


allrows = {}
for run in args:
    rows = list(task_rows(run))
    allrows[run] = rows
    if not rows:
        continue
    m = lambda k: S.mean(r[k] for r in rows if r[k] is not None)
    print(f"{Path(run).name}: n={len(rows)} dur {m('duration_s'):.0f}s  calls {m('llm_calls'):.1f}  llm {m('llm_s'):.0f}s  "
          f"tool {m('tool_s'):.0f}s  out/task {m('completion_tok') + m('thinking_tok'):.0f} "
          f"(think {m('thinking_tok'):.0f})  out/call {(m('completion_tok') + m('thinking_tok')) / m('llm_calls'):.0f}  "
          f"prompt/call {m('prompt_tok') / m('llm_calls'):.0f}  resolved {sum(bool(r['resolved']) for r in rows)}")
if jout:
    Path(jout).write_text(json.dumps(allrows, indent=1))
