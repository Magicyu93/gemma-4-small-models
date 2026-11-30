#!/usr/bin/env python3
"""Import a private Kaggle timing kernel's output (scripts/v31b/kaggle_l4) as a local run folder, so that
scripts/eval/run_summary.py and scripts/trace_to_viz.py treat it like any other run.

usage: kaggle_to_results.py KERNEL_OUT_DIR RUN_NAME [--model NAME]
  KERNEL_OUT_DIR  what `kaggle kernels output` downloaded (has l4_timing/summary.jsonl, results_<model>/, sub_<model>/)
  RUN_NAME        folder name under results/ (e.g. kaggle_l4_v24i5_31b)

Writes results/RUN_NAME/: task_results.jsonl + summary.json (from the kernel's per-task events, in run order),
run_info.txt, traces/, logs/, submission_snapshot/ (the submission as run), kaggle/ (summary.jsonl, kernel log,
vLLM log), and patches/ + test_outputs/ when the kernel saved them (kernels from 2026-11-28 on).
"""
import json, shutil, sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
src, name = Path(sys.argv[1]), sys.argv[2]
model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else None
out = P / "results" / name
if out.exists():
    sys.exit(f"{out} exists; remove it first")

summ = src / "l4_timing" / "summary.jsonl"
events = [json.loads(l) for l in summ.open() if l.strip()]
models = sorted({e["model"] for e in events if e.get("event") == "task"})
model = model or models[0]
res = src / "l4_timing" / f"results_{model}"
tasks = [e for e in events if e.get("event") == "task" and e["model"] == model]
limits = next((e for e in events if e.get("event") == "limits" and e["model"] == model), {})

out.mkdir(parents=True)
for sub in ("traces", "logs", "patches", "test_outputs"):
    if (res / sub).exists():
        shutil.copytree(res / sub, out / sub)
if (src / f"sub_{model}").exists():
    shutil.copytree(src / f"sub_{model}", out / "submission_snapshot")
(out / "kaggle").mkdir()
shutil.copy(summ, out / "kaggle" / "summary.jsonl")
for f in list(src.glob("*.log")) + list((src / "l4_timing").glob(f"vllm_{model}.log")):
    shutil.copy(f, out / "kaggle" / f.name)

repo = lambda t: {"fastapi": "fastapi/fastapi", "rich": "Textualize/rich", "requests": "psf/requests",
                  "httpx": "encode/httpx"}.get(t.split("_")[0], t.split("_")[0])
with (out / "task_results.jsonl").open("w") as f:
    for i, e in enumerate(tasks, 1):
        f.write(json.dumps({"instance_id": e["task"], "repo": repo(e["task"]), "resolved": bool(e["resolved"]),
                            "agent_patch_size": e.get("patch"), "test_exit_code": e.get("test_exit_code"),
                            "duration_seconds": e.get("agent_s"), "error": e.get("error") or None,
                            "tool_calls": e.get("tool_calls"), "total_llm_calls": e.get("llm_calls"),
                            "task_index": i}) + "\n")
valid112 = {l.strip() for l in open(P / "task_lists/gradeable_correct_deps.txt") if l.strip()}
valid47 = {l.strip() for l in open(P / "task_lists/valid47.txt") if l.strip()}
pick = lambda s: {"tasks": sum(e["task"] in s for e in tasks), "resolved": sum(e["task"] in s and e["resolved"] for e in tasks)}
json.dump({"tasks": len(tasks), "resolved": sum(e["resolved"] for e in tasks),
           "errors": sum(bool(e.get("error")) for e in tasks), "gradeable_correct_deps": pick(valid112),
           "valid47": pick(valid47), "env": "kaggle (private kernel, competition wheels, subprocess sandbox, 4x L4)"},
          (out / "summary.json").open("w"), indent=1)
saved = (res / "patches").exists()
(out / "run_info.txt").write_text(
    f"mode agent  backend kaggle vLLM {model} (4x L4, TP 4)  env kaggle (competition wheels, subprocess sandbox, "
    f"host notebook setup incl. events compaction token_threshold 14336)\n"
    f"limits: --max-tool-calls {limits.get('max_tool_calls', '')} --max-turns {limits.get('max_turns', '')} "
    f"--max-time-minutes {limits.get('max_time_minutes', '')} --timeout-seconds {limits.get('timeout_seconds', '')}\n"
    f"source: {src}\n"
    + ("" if saved else "patches: not saved by this kernel (only their sizes); grader test logs: not saved\n"))
print(f"{out}: {len(tasks)} tasks, resolved {sum(e['resolved'] for e in tasks)}, patches {'saved' if saved else 'NOT saved'}")
