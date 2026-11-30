#!/usr/bin/env python3
"""A layout-shifted copy of the bench24 tasks: the top-level tests/ folder is moved inside the package
(rich/tests, fastapi/tests, src/requests/tests), as in numpy-style repositories. None of our four repositories has
that layout, the hidden test's repositories may. Output: local_env/layout/{envs,snapshots} in the layout that
scripts/local_env/run_folders.py takes through SWE_ENVS_DIR and SWE_SNAPSHOTS_DIR.
usage: python3 -B scripts/layout/make_layout_set.py          tests moved inside the package -> local_env/layout
       python3 -B scripts/layout/make_layout_set.py lib      the package moved under lib/ (lib/rich, lib/fastapi,
                                                             lib/requests), tests stay -> local_env/layout_lib"""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

P = Path(__file__).resolve().parents[2]
LIB = "lib" in sys.argv[1:]
OUT = P / ("local_env/layout_lib" if LIB else "local_env/layout")
TASKS = ("fastapi_11194 fastapi_14301 fastapi_14303 fastapi_14372 fastapi_14455 fastapi_14458 fastapi_14463 fastapi_14492 "
         "fastapi_14786 fastapi_14794 fastapi_9425 rich_3006 requests_6644 requests_7205 requests_7309 requests_7315 "
         "requests_7427 rich_2725 rich_3454 rich_3468 rich_3518 rich_3882 rich_3905 rich_4077").split()
PKG = {"fastapi": "fastapi", "rich": "rich", "requests": "src/requests"}
manifest = json.load(open(P / "local_env/envs/manifest.json"))
new_manifest = {}
for name, m in manifest.items():
    sel = [t for t in m["tasks"] if t in TASKS]
    if not sel:
        continue
    src, dst = P / "local_env/envs" / name, OUT / "envs" / name
    dst.mkdir(parents=True, exist_ok=True)
    for sub in os.listdir(src):
        if sub != "tasks.jsonl" and not (dst / sub).exists():
            os.symlink(src / sub, dst / sub)
    rows = [json.loads(l) for l in open(src / "tasks.jsonl")]
    with open(dst / "tasks.jsonl", "w") as f:
        for r in rows:
            if r["instance_id"] not in sel:
                continue
            pkg = PKG[r["instance_id"].split("_")[0]]
            leaf = pkg.split("/")[-1]
            for k in ("patch", "test_patch"):
                if LIB:
                    r[k] = re.sub(r"(?m)^((?:diff --git |--- |\+\+\+ ).*)$", lambda mo: re.sub(r"\b([ab])/%s/" % re.escape(pkg), r"\1/lib/%s/" % leaf, mo.group(1)), r[k])
                    continue
                r[k] = re.sub(r"(?m)^((?:diff --git |--- |\+\+\+ ).*?)\b([ab])/tests/", lambda mo: "%s%s/%s/tests/" % (mo.group(1), mo.group(2), pkg), r[k])
                r[k] = re.sub(r"(?m)^(diff --git a/\S+ )b/tests/", r"\1b/%s/tests/" % pkg, r[k])
            f.write(json.dumps(r) + "\n")
            snap = OUT / "snapshots" / (r["instance_id"] + ".tgz")
            if not snap.exists():
                snap.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=str(OUT)) as tmp:
                    subprocess.run(["tar", "-xzf", str(P / "competition_data/snapshots" / (r["instance_id"] + ".tgz")), "-C", tmp], check=True)
                    assert os.path.isdir(os.path.join(tmp, "tests")) and os.path.isdir(os.path.join(tmp, pkg)), r["instance_id"]
                    if LIB:
                        os.makedirs(os.path.join(tmp, "lib"), exist_ok=True)
                        shutil.move(os.path.join(tmp, pkg), os.path.join(tmp, "lib", pkg.split("/")[-1]))
                    else:
                        shutil.move(os.path.join(tmp, "tests"), os.path.join(tmp, pkg, "tests"))
                    subprocess.run(["tar", "-czf", str(snap), "-C", tmp, "."], check=True)
    new_manifest[name] = dict(m, tasks=sel)
json.dump(new_manifest, open(OUT / "envs/manifest.json", "w"), indent=1)
print("folders %d, tasks %d, snapshots %d" % (len(new_manifest), sum(len(m["tasks"]) for m in new_manifest.values()), len(list((OUT / "snapshots").glob("*.tgz")))))
