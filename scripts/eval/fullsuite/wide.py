#!/usr/bin/env python3
"""Whole-suite regressions ("did the patch break other code?"): inputs and results of scripts/eval/fullsuite/run.sh.

  wide.py build <set> <dir>   write <dir>/patches/<task>.patch and <dir>/ids.txt for base1 | base2 | gold | <run>
                              (a run's patches without their test-file sections: the grader drops those too)
  wide.py parse               read every results/fullsuite/<set>/out/*.txt -> results/fullsuite/wide.json

wide.json = {"base": {task: {"passed": n, "kept": n, "failed": n, "secs", "rc"}},
             "runs": {run: {task: {"broken": n, "of": kept, "ids": [first 5], "rc": pytest exit code}}}}
kept   = tests that pass on base in both base runs and still pass with the gold patch (a test the reference fix
         breaks, or whose file no longer imports with it, is one the task's test patch rewrites: an intended change)
broken = kept tests that fail with the run's patch (a test file that fails to import fails all of its tests).
A set is only reported once every one of its tasks has an output (run.sh still going -> left out).
A patch whose suite run was cut by the time limit (rc 124) only counts the failures seen until then.
"""
from __future__ import annotations

import base64
import json
import re
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FS = ROOT / "results" / "fullsuite"
OUT = FS / "wide.json"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from patch_targets import is_test  # noqa: E402

PROTECTED = re.compile(r"(^|/)(conftest\.py|pytest\.ini|tox\.ini|setup\.cfg|pyproject\.toml)$")


def strip_tests(patch: str) -> str:
    """the patch without sections that touch test or test-config files"""
    keep = []
    for sec in re.split(r"(?m)^(?=diff --git |--- a/|--- /dev/null)", patch):
        m = re.search(r"(?m)^\+\+\+ b/(\S+)", sec) or re.search(r"(?m)^--- a/(\S+)", sec)
        if m and (is_test(m.group(1)) or PROTECTED.search(m.group(1))):
            continue
        keep.append(sec)
    out = "".join(keep)
    # a 'diff --git' header left without its body (the body was split off and dropped) is harmless to git apply
    return out if re.search(r"(?m)^\+\+\+ ", out) else ""


def build(name: str, out: Path):
    (out / "patches").mkdir(parents=True, exist_ok=True)
    ids = []
    for line in open(ROOT / "competition_data" / "tasks.jsonl"):
        t = json.loads(line)
        tid = t["instance_id"]
        if name in ("base1", "base2"):
            patch = ""
        elif name == "gold":
            patch = strip_tests(t["patch"])
        else:
            f = ROOT / "results" / name / "patches" / f"{tid}.patch"
            patch = strip_tests(f.read_text(errors="replace")) if f.is_file() else ""
            if not patch.strip():
                continue
        (out / "patches" / f"{tid}.patch").write_text(patch if patch.endswith("\n") or not patch else patch + "\n")
        ids.append(tid)
    (out / "ids.txt").write_text("\n".join(ids) + "\n")
    print(f"{name}: {len(ids)} patches -> {out.relative_to(ROOT)}")


def read_out(path: Path):
    m = re.search(r"FULLSUITE (\S+)", path.read_text(errors="replace"))
    if not m:
        return None
    try:
        return json.loads(zlib.decompress(base64.b64decode(m.group(1))))
    except Exception:
        return None


def fails(r: dict) -> tuple[set, set]:
    """(failed test ids, test files that failed as a whole: import or collection error)"""
    return set(r["failed"]), {x for x in r["failed"] if "::" not in x}


def parse():
    sets, partial = {}, []
    for d in sorted(FS.iterdir()):
        if not (d / "out").is_dir() or not (d / "ids.txt").is_file():
            continue
        want = set((d / "ids.txt").read_text().split())
        outs = {p.stem: read_out(p) for p in (d / "out").glob("*.txt")}
        if want - set(outs):            # still running (or stopped half way): not reported until every task is in
            partial.append(f"{d.name} {len(want & set(outs))}/{len(want)}")
            continue
        sets[d.name] = outs
    b1, b2, gold = sets.get("base1", {}), sets.get("base2", {}), sets.get("gold", {})
    res = {"base": {}, "runs": {}}
    stable = {}                       # task -> tests that pass on base every time and that the gold patch keeps
    for tid in set(b1) | set(b2):
        runs = [r for r in (b1.get(tid), b2.get(tid)) if r]
        if not runs:
            continue
        p = set(runs[0]["passed"])
        for r in runs[1:]:
            p &= set(r["passed"])
        res["base"][tid] = {"passed": len(p), "failed": len({x for r in runs for x in r["failed"]}),
                            "secs": max(r["secs"] for r in runs), "rc": max(r["rc"] for r in runs)}
        for r in runs + ([gold[tid]] if gold.get(tid) else []):
            bad, files = fails(r)
            p = {x for x in p if x not in bad and x.split("::", 1)[0] not in files}
        stable[tid] = p
        res["base"][tid]["kept"] = len(p)
    for name, outs in sets.items():
        if name in ("base1", "base2", "gold"):
            continue
        rows = {}
        for tid, r in outs.items():
            if r is None or tid not in stable:
                continue
            bad, files = fails(r)
            broken = sorted(x for x in stable[tid] if x in bad or x.split("::", 1)[0] in files)
            rows[tid] = {"broken": len(broken), "of": len(stable[tid]), "ids": broken[:5], "rc": r["rc"]}
        res["runs"][name] = rows
    tmp = OUT.with_name(f".{OUT.name}.tmp")
    tmp.write_text(json.dumps(res))
    tmp.replace(OUT)
    for name, rows in sorted(res["runs"].items()):
        most = sum(1 for r in rows.values() if r["of"] and r["broken"] * 2 >= r["of"])
        print(f"{name}: {len(rows)} patches, {sum(1 for r in rows.values() if r['broken'])} break existing tests "
              f"({most} break half the suite or more), {sum(1 for r in rows.values() if r['rc'] == 124)} cut by the "
              f"time limit")
    if partial:
        print("not finished, left out:", ", ".join(partial))


if __name__ == "__main__":
    if sys.argv[1:2] == ["build"]:
        build(sys.argv[2], ROOT / sys.argv[3] if not Path(sys.argv[3]).is_absolute() else Path(sys.argv[3]))
    elif sys.argv[1:2] == ["parse"]:
        parse()
    else:
        sys.exit(__doc__)
