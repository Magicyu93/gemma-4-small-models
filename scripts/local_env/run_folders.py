"""Run the official swegemma eval once per local_env/envs/ folder and merge the results into one results dir.

Called by scripts/eval_fixed.sh; can also be run directly for gold/empty checks:
  .venv/bin/python scripts/local_env/run_folders.py --mode gold --submission submissions/v6_e4b \
      --results results/envcheck_gold --concurrency 4

  --mode agent   the submission's agent (needs the vLLM server; eval_fixed.sh checks it)
  --mode gold    the task's reference patch instead of the agent (scripts/task_validity/gold_check.py)
  --mode empty   no patch (--skip-agent-patch)
  --mode probe   apply a patch and run a check script instead of the agent (scripts/task_validity/probe_check.py)

Each folder runs as its own `swegemma eval --tasks local_env/envs/<folder>/tasks.jsonl ...` with its own TMPDIR:
the harness caches unpacked wheels in $TMPDIR/swegemma_sp_cache_v8/sp_base.tar keyed by name only, so a shared
TMPDIR would give every folder the first folder's packages. A simple scheduler keeps the total number of tasks in
flight at --concurrency. A folder whose results already hold every selected task is skipped (rerun = resume).
Unknown arguments are passed through to swegemma eval (budget flags etc.).
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

P = Path(__file__).resolve().parents[2]
# SWE_ENVS_DIR / SWE_SNAPSHOTS_DIR: another set of environment folders and snapshots (ood_data/envs, 2026-11-28)
ENVS = Path(os.environ["SWE_ENVS_DIR"]) if os.environ.get("SWE_ENVS_DIR") else P / "local_env/envs"
SNAPSHOTS = Path(os.environ["SWE_SNAPSHOTS_DIR"]) if os.environ.get("SWE_SNAPSHOTS_DIR") else P / "competition_data/snapshots"
MERGE_DIRS = ("patches", "traces", "test_outputs", "logs")


def done_ids(res_dir):
    f = res_dir / "task_results.jsonl"
    if not f.exists():
        return set()
    return {json.loads(l)["instance_id"] for l in f.read_text().splitlines() if l.strip()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("agent", "gold", "empty", "probe"), default="agent")
    ap.add_argument("--submission", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--task-ids", nargs="+")
    args, passthrough = ap.parse_known_args()

    manifest = json.loads((ENVS / "manifest.json").read_text())
    want = set(args.task_ids) if args.task_ids else None
    res = (P / args.results) if not Path(args.results).is_absolute() else Path(args.results)
    groups = res / "groups"
    groups.mkdir(parents=True, exist_ok=True)

    jobs = []
    for name, m in manifest.items():
        sel = [t for t in m["tasks"] if want is None or t in want]
        if not sel:
            continue
        if set(sel) <= done_ids(groups / name):
            print(f"skip {name}: all {len(sel)} tasks already done", flush=True)
            continue
        jobs.append((name, m, sel))
    if want:
        unknown = want - {t for m in manifest.values() for t in m["tasks"]}
        if unknown:
            sys.exit(f"task ids not in any folder: {sorted(unknown)}")
    jobs.sort(key=lambda j: -len(j[2]))

    base = [str(P / ".venv/bin/swegemma")]
    if args.mode == "agent" and os.environ.get("SWE_KAGGLE_COMPACTION") == "1":   # Kaggle's compaction settings
        base = [str(P / ".venv/bin/python"), str(P / "scripts/local_env/compact_eval.py")]
    if args.mode == "gold":
        base = [str(P / ".venv/bin/python"), str(P / "scripts/task_validity/gold_check.py")]
    if args.mode == "probe":    # PROBE_PATCHES / PROBE_CHECK / PROBE_OUT / PROBE_HIDDEN from the environment
        base = [str(P / ".venv/bin/python"), str(P / "scripts/task_validity/probe_check.py")]
    running, free = [], args.concurrency
    total = len(jobs)
    while jobs or running:
        for proc, name, slots, t0 in list(running):
            if proc.poll() is not None:
                running.remove((proc, name, slots, t0))
                free += slots
                # the harness's wheel-tar cache (~35 MB per task) is rebuilt every run and never read afterwards
                shutil.rmtree(groups / f"{name}.tmp", ignore_errors=True)
                print(f"done {name} (exit {proc.returncode}, {time.time() - t0:.0f}s)", flush=True)
        while jobs:
            name, m, sel = jobs[0]
            slots = min(len(sel), args.concurrency)
            if slots > free and running:
                break
            jobs.pop(0)
            out = groups / name
            tmp = groups / f"{name}.tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            cmd = base + ["eval", "--tasks", str(ENVS / name / "tasks.jsonl"),
                          "--snapshots-dir", str(SNAPSHOTS),
                          "--submission-dir", args.submission, "--results-dir", str(out),
                          "--sandbox", "docker", "--image", m["image"], "--display", "quiet",
                          "--concurrency", str(slots), "--task-ids", *sel]
            if args.mode == "empty":
                cmd.append("--skip-agent-patch")
            cmd += passthrough
            env = dict(os.environ, TMPDIR=str(tmp))
            log = open(groups / f"{name}.log", "w")
            proc = subprocess.Popen(cmd, cwd=P, env=env, stdout=log, stderr=subprocess.STDOUT)
            running.append((proc, name, slots, time.time()))
            free -= slots
            print(f"start {name}: {len(sel)} tasks, concurrency {slots} "
                  f"({total - len(jobs)}/{total} started)", flush=True)
        time.sleep(5)

    merge(res, groups, manifest, want)


def merge(res, groups, manifest, want):
    rows = []
    for name in manifest:
        g = groups / name
        f = g / "task_results.jsonl"
        if not f.exists():
            continue
        for line in f.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                if want is None or r["instance_id"] in want:
                    r["env_folder"] = name
                    rows.append(r)
        for d in MERGE_DIRS:
            if (g / d).is_dir():
                (res / d).mkdir(exist_ok=True)
                for item in (g / d).iterdir():
                    if item.is_file():
                        dst = res / d / item.name   # hard link: same file under both paths, stored once
                        dst.unlink(missing_ok=True)
                        try:
                            os.link(item, dst)
                        except OSError:
                            shutil.copy2(item, dst)
    rows.sort(key=lambda r: r["instance_id"])
    (res / "task_results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    def subset(fname):
        p = P / "task_lists" / fname
        ids = {l.strip() for l in p.read_text().splitlines() if l.strip()} if p.exists() else set()
        rs = [r for r in rows if r["instance_id"] in ids]
        return {"tasks": len(rs), "resolved": sum(bool(r["resolved"]) for r in rs)}

    summary = {
        "tasks": len(rows),
        "resolved": sum(bool(r["resolved"]) for r in rows),
        "errors": sum(1 for r in rows if r.get("error")),
        "gradeable_correct_deps": subset("gradeable_correct_deps.txt"),
        "valid47": subset("valid47.txt"),
        "env": "local_env/envs (corrected dependencies, scripts/eval_fixed.sh)",
    }
    (res / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
