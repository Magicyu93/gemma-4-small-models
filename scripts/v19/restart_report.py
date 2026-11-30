#!/usr/bin/env python3
"""v20 mechanics from a run's traces: per task, was a restart asked (helper refusal), did the agent reply (turn ends,
harness nudge, clean history), was setup the first call of each new history, did a source edit land and when, and
the outcome. With --vs <run> the same tasks' outcome and first landed edit in another run are shown beside it.

usage: restart_report.py results/<run> [--vs results/<other>] [--all]
"""
import json
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

run = Path(sys.argv[1])
vs = Path(sys.argv[sys.argv.index("--vs") + 1]) if "--vs" in sys.argv else None
show_all = "--all" in sys.argv


def results(r):
    out = {}
    f = r / "task_results.jsonl"
    if f.exists():
        for l in f.read_text().splitlines():
            if l.strip():
                j = json.loads(l)
                out[j["instance_id"]] = bool(j.get("resolved"))
    return out


def first_land(r, t):
    p = r / "traces" / f"trace_{t}.json"
    if not p.exists():
        return None
    ev = [e for e in A.load(p) if e.kind == "call" and e.author in ("coder", "swe_agent") and e.peer is not None]
    ok = [e for e in ev if e.tool == "edit_file" and e.peer.result_json().get("status") == "ok"]
    return round(ok[0].t) if ok else None


res, res_vs = results(run), results(vs) if vs else {}
rows = []
for p in sorted((run / "traces").glob("trace_*.json")):
    t = p.name[6:-5]
    ev = A.load(p)
    calls = [e for e in ev if e.kind == "call" and e.peer is not None]
    refusals = [e for e in calls if "This attempt is over" in (e.peer.content or "")]
    nudges = [e for e in ev if e.kind == "nudge"]
    said = [e for e in ev if e.kind in ("final", "text") and (e.content or "").strip().strip(".").upper() == "RESTART"]
    # histories: the task message and every nudge start one; what is the first call of each?
    starts = [e for e in ev if e.kind in ("task", "nudge")]
    first_setup = 0
    for s in starts:
        nxt = next((e for e in ev if e.kind == "call" and e.t >= s.t and ev.index(e) > ev.index(s)), None)
        if nxt is not None and nxt.tool == "run_skill_script" and "setup" in str(nxt.args.get("file_path", "")):
            first_setup += 1
    ok = [e for e in calls if e.tool == "edit_file" and e.peer.result_json().get("status") == "ok"]
    bad = [e for e in calls if e.tool == "edit_file" and e.peer.result_json().get("status") != "ok"]
    land = round(ok[0].t) if ok else None
    after_restart = bool(ok and refusals and ok[0].t > refusals[0].t)
    peak = max([(e.usage or {}).get("prompt_tokens") or 0 for e in ev] or [0])
    malformed = sum(1 for e in ev if e.kind in ("final", "text") and (e.content or "").startswith("<|tool_call>"))
    rows.append(dict(task=t, ok=res.get(t), refusals=len(refusals), first_ref=round(refusals[0].t) if refusals else None,
                     said=len(said), nudges=len(nudges), histories=len(starts), first_setup=first_setup, land=land,
                     after=after_restart, n_ok=len(ok), n_bad=len(bad), peak=peak, malformed=malformed,
                     end=round(max(e.t for e in ev)), calls=len(calls),
                     vs_ok=res_vs.get(t) if vs else None, vs_land=first_land(vs, t) if vs else None))

n = len(rows)
asked = [r for r in rows if r["refusals"]]
print("%s: %d tasks, resolved %d%s" % (run.name, n, sum(bool(r["ok"]) for r in rows),
                                        " | %s on the same tasks: %d" % (vs.name, sum(bool(r["vs_ok"]) for r in rows)) if vs else ""))
print("restart asked in %d tasks (%d refusals); the agent replied RESTART %d times; nudges %d; new histories that began "
      "with setup: %d of %d" % (len(asked), sum(r["refusals"] for r in rows), sum(r["said"] for r in rows),
                                sum(r["nudges"] for r in rows), sum(r["first_setup"] for r in rows),
                                sum(r["histories"] for r in rows)))
print("of the %d tasks with a restart: a source edit landed afterwards in %d, resolved %d%s" % (
    len(asked), sum(r["after"] for r in asked), sum(bool(r["ok"]) for r in asked),
    " (%s: landed %d, resolved %d)" % (vs.name, sum(r["vs_land"] is not None for r in asked),
                                       sum(bool(r["vs_ok"]) for r in asked)) if vs else ""))
print("no restart: %d tasks, resolved %d | edit_file ok/failed %d/%d | malformed calls %d | peak prompt median %d | ended >= 470 s: %d"
      % (n - len(asked), sum(bool(r["ok"]) for r in rows if not r["refusals"]), sum(r["n_ok"] for r in rows),
         sum(r["n_bad"] for r in rows), sum(r["malformed"] for r in rows),
         sorted(r["peak"] for r in rows)[n // 2] if n else 0, sum(r["end"] >= 470 for r in rows)))
print()
for r in rows:
    if not show_all and not r["refusals"] and r["ok"] == r["vs_ok"]:
        continue
    print("  %-14s %s%s | restart asked x%d at %4ss, said %d, nudges %d, histories %d (setup first %d) | first landed edit %5ss%s | "
          "edits ok/failed %d/%d | calls %3d peak %5d end %3ss%s"
          % (r["task"], "OK" if r["ok"] else "--", "" if not vs else " (was %s)" % ("OK" if r["vs_ok"] else "--"),
             r["refusals"], r["first_ref"] if r["first_ref"] is not None else "-", r["said"], r["nudges"], r["histories"],
             r["first_setup"], r["land"] if r["land"] is not None else "never", " AFTER RESTART" if r["after"] else "",
             r["n_ok"], r["n_bad"], r["calls"], r["peak"], r["end"],
             "" if not vs else " | before: first edit %ss" % (r["vs_land"] if r["vs_land"] is not None else "never")))
