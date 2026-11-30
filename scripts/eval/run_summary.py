#!/usr/bin/env python3
"""results/run_summary.html: the one results file. Every eval run's totals and per-task outcomes.

Reads results/*/task_results.jsonl (a finished run) or results/*/groups/*/task_results.jsonl (an eval_fixed.sh run
still in progress) and writes one self-contained HTML page (open it in a browser). This script only collects the
data; the page (layout, tables, charts) is scripts/eval/run_summary_template.html, which renders everything from
the embedded JSON. One task-set choice (valid112 / valid47 / Kaggle 50 / all 129) at the top of the page scopes every number.
  - Overview of one run (optionally against a second): resolved, where tasks stop, levels reached, validation
  - Runs: every run side by side; Tasks x runs: ✓ resolved, · not resolved, E = harness error before the model
    was called (says nothing about the agent), blank = task not in that run

  - Pipeline (scripts/eval/task_nature.py, stages.py, metrics.py; cached per run in results/<run>/eval_metrics.json):
    1 the task (solvable / clear / example), 2 localization (file / function / lines shown to the model and aimed
    at by its edit attempts), 3 edit (the final patch against the gold patch, tests fixed and broken), 4 validation
    (did it run the example the statement gives, does it check its work, is the check right, regressions), plus the first stage that failed per task.
  - Diagnosis: failure labels / ends / flags, and budget; a per-task table for any run; the matrices can show the
    label, the failed stage or the identified level instead of resolved.
  - Knowledge base tab: docs/knowledge_base.md (facts, experiments and what came of them), converted by kb.py; its
    {run:NAME} / {runs:NAME} tokens become live scores for the chosen task set.
  - Task ids (Run detail, the task drawer, the Tasks x runs cells) link to that task's trace in the LLM visualizer:
    http://127.0.0.1:8765/?trace=<run>/<task>__PASS|FAIL.jsonl. Start it with scripts/viz.sh; VIZ_URL=http://host:port
    at generation time points the links somewhere else.

valid47 = task_lists/valid47.txt, valid112 = task_lists/gradeable_correct_deps.txt (gold passes with corrected deps),
Kaggle 50 = task_lists/kaggle50.txt (the tasks of the private Kaggle kernel runs, results/kaggle_l4_*).
eval.sh and eval_fixed.sh rerun this at the end of every eval. Run it by hand for in-progress numbers:
  python3 scripts/eval/run_summary.py
The file is written to a temp name and renamed, so two evals finishing together can't leave a half-written file.
"""
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "results"
OUT_HTML = RES / "run_summary.html"
VIZ = ROOT / "viz"   # converted traces, one folder per run: what the LLM visualizer serves
# earlier versions wrote these; the user wants one copy, so they are removed
OLD_OUTPUTS = [RES / "run_summary.md", RES / "run_summary.csv", RES / "run_summary_runs.csv"]


def read_list(name):
    return {l.strip() for l in (ROOT / "task_lists" / name).read_text().splitlines() if l.strip()}


def task_key(iid):
    repo, num = iid.rsplit("_", 1)
    return (repo, int(num)) if num.isdigit() else (repo, 0)


def load_rows(run_dir):
    """Per-task rows of a run, keyed by instance_id. A finished run has a merged top-level file; an
    eval_fixed.sh run in progress only has the per-folder files under groups/."""
    top = run_dir / "task_results.jsonl"
    files = [top] if top.exists() and (run_dir / "summary.json").exists() else \
        sorted(run_dir.glob("groups/*/task_results.jsonl")) or ([top] if top.exists() else [])
    rows = {}
    for f in files:
        for line in f.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                rows[r["instance_id"]] = r
    return rows, files


def running_dirs():
    try:
        out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    except OSError:
        return set()
    return set(re.findall(r"--results\s+(?:\S*/)?results/([^/\s]+)", out))


def run_meta(run_dir, rows, files, running, n_planned):
    info = (run_dir / "run_info.txt").read_text() if (run_dir / "run_info.txt").exists() else ""
    name = run_dir.name
    model = "e4b" if "e4b" in name else "e2b" if "e2b" in name else "31b" if "31b" in name else "?"
    env = "fixed" if "local_env/envs" in info or "fixed" in name else "kaggle" if name.startswith("kaggle_") else "stock"
    m = re.search(r"--max-tool-calls (\d+)", info)
    n = len(rows)
    no_model = sum(1 for r in rows.values() if not r.get("total_llm_calls"))
    if name in running:
        status = "running"
    elif not (run_dir / "summary.json").exists():
        status = "incomplete"
    else:
        status = "complete"
    if n and no_model == n:
        status = "INVALID (model never called)"
    updated = max((f.stat().st_mtime for f in files), default=run_dir.stat().st_mtime)
    return {
        "run": name, "model": model, "env": env, "status": status,
        "kind": "smoke" if name.startswith("sanity") or "smoke" in name else "full",
        "tool_call_budget": m.group(1) if m else "",
        "tasks_run": n, "planned": n_planned or "",
        "resolved": sum(1 for r in rows.values() if r.get("resolved")),
        "errors": sum(1 for r in rows.values() if r.get("error")),
        "no_model_calls": no_model,
        "updated": dt.datetime.fromtimestamp(updated).strftime("%Y-%m-%d %H:%M"),
    }


def planned_tasks(name, n_rows):
    """Planned task count, from the run name's convention (all129/fixed129/valid47)."""
    for tag, k in (("129", 129), ("valid47", 47)):
        if tag in name:
            return k
    return n_rows


def cell(r):
    if r is None:
        return ""
    if not r.get("total_llm_calls") and r.get("error"):
        return "E"
    return 1 if r.get("resolved") else 0


def trace_files(run, order):
    """One character per task: P or F when viz/<run>/<task>__PASS|FAIL.jsonl exists (scripts/trace_to_viz.py writes
    them at the end of an eval), a space when the task has no converted trace. The page links task ids to these."""
    have = {}
    for f in (VIZ / run).glob("*__*.jsonl"):
        task, tag = f.stem.rsplit("__", 1)
        have[task] = tag[:1]
    return "".join(have.get(t, " ") for t in order)


def write_atomic(path, text):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    tmp.replace(path)


def main():
    valid47, valid112 = read_list("valid47.txt"), read_list("gradeable_correct_deps.txt")
    tasks = {}
    with open(ROOT / "competition_data" / "tasks.jsonl") as f:
        for line in f:
            t = json.loads(line)
            tasks[t["instance_id"]] = t["repo"]
    order = sorted(tasks, key=task_key)

    running = running_dirs()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import metrics as em
    import task_nature
    runs = []
    for d in sorted(p for p in RES.iterdir() if p.is_dir()):
        rows, files = load_rows(d)
        if not rows:
            continue
        meta = run_meta(d, rows, files, running, planned_tasks(d.name, len(rows)))
        try:
            diag = em.run_metrics(d)
        except Exception as ex:   # the summary must still be written
            print(f"run_summary: diagnosis failed for {d.name}: {type(ex).__name__}: {ex}", file=sys.stderr)
            diag = {}
        runs.append((meta, rows, diag))
    # fixed-env runs first (the comparable ones), then stock; full runs before smoke tests
    natural = lambda name: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", name)]   # v4 before v16
    runs.sort(key=lambda mr: (mr[0]["env"] != "fixed", mr[0]["kind"] != "full", mr[0]["model"], natural(mr[0]["run"])))
    try:
        nature = task_nature.all_nature()
    except Exception as ex:   # the summary must still be written
        print(f"run_summary: task nature failed: {type(ex).__name__}: {ex}", file=sys.stderr)
        nature = {}

    data = {
        "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "tasks": order, "repo": [tasks[t].split("/")[-1] for t in order],
        "lists": {"v47": sorted(valid47), "v112": sorted(valid112), "k50": sorted(read_list("kaggle50.txt"))},
        "cols": em.COLS, "labels": em.LABELS, "ends": em.ENDS, "stages": em.stages.STAGES,
        "baseline": {env: em.baseline(env)["__sig__"] for env in ("fixed", "stock")},
        "nature": {"cols": NATURE_COLS, "t": {tid: [r.get(c, "") for c in NATURE_COLS] for tid, r in nature.items()}},
        "wide_runs": sorted(em.wide()["runs"]),
        # where the LLM visualizer (scripts/viz.sh) listens; empty = port 8765 on the host the page is opened from
        "viz_url": os.environ.get("VIZ_URL", ""),
        "runs": [{"name": m["run"], "model": m["model"], "env": m["env"], "kind": m["kind"], "status": m["status"],
                  "budget": m["tool_call_budget"], "planned": m["planned"], "updated": m["updated"],
                  "res": "".join(str(cell(rows.get(t))) if t in rows else " " for t in order),
                  "viz": trace_files(m["run"], order),
                  "t": {tid: [r.get(c, "") for c in em.COLS] for tid, r in diag.items()}}
                 for m, rows, diag in runs],
    }
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    try:   # the Knowledge base tab: docs/knowledge_base.md
        import kb
        kb_html = kb.render()
    except Exception as ex:   # the summary must still be written
        print(f"run_summary: knowledge base failed: {type(ex).__name__}: {ex}", file=sys.stderr)
        kb_html = ""
    # the data goes in last, so nothing inside it is ever taken for a placeholder
    write_atomic(OUT_HTML, TEMPLATE.read_text().replace("%KB%", kb_html).replace("%DATA%", blob))
    for old in OLD_OUTPUTS:
        old.unlink(missing_ok=True)
    print(f"wrote {OUT_HTML.relative_to(ROOT)} ({len(runs)} runs)")


TEMPLATE = Path(__file__).resolve().parent / "run_summary_template.html"
NATURE_COLS = ["repo", "solvable", "why", "hidden", "hidden_str", "targets", "guards", "suite_tests", "gold_files",
               "gold_funcs", "gold_lines", "gold_new", "kind", "words", "clarity", "names_file", "names_func",
               "names_ident", "example", "ex_kind", "ex_lines", "ex_net", "judge_explains", "judge_repro", "judge_locates", "judge_sufficient",
               "judge_missing", "judge_why", "title"]

if __name__ == "__main__":
    sys.exit(main())
