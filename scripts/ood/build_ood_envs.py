#!/usr/bin/env python3
"""Environment folders for the gradable cp313 tasks of ozgung/g4-oodc, in the layout scripts/local_env/run_folders.py
runs (one folder per repository: tasks.jsonl + wheels/ + an entry in manifest.json), under ood_data/envs.
Run after scripts/ood/fetch_oodc.py. Nothing from the dataset is executed here."""
import json, os, re
from pathlib import Path

P = Path(__file__).resolve().parents[2]
BASE, ENVS = P / "ood_data/g4-oodc", P / "ood_data/envs"
sel = json.load(open(BASE / "gradable_cp313.json"))
man = json.load(open(BASE / "wheels/x86_64-cp313/manifest.json"))
rows = {json.loads(l)["instance_id"]: json.loads(l) for l in open(BASE / "tasks.jsonl")}
manifest, missing = {}, []
by_key = {}
for t in sel["tasks"]:
    by_key.setdefault(sel["manifest_key"][t], []).append(t)
for key, ts in sorted(by_key.items()):
    name = "ood-" + re.sub(r"[^A-Za-z0-9]+", "-", key).strip("-").lower()
    d = ENVS / name
    (d / "wheels").mkdir(parents=True, exist_ok=True)
    ok = True
    for w in man[key]:
        src, dst = BASE / "wheels/house" / w, d / "wheels" / w
        if not src.exists():
            missing.append(w); ok = False
            continue
        if not dst.exists():
            os.link(src, dst)
    for t in ts:
        if not (BASE / "snapshots" / (t + ".tgz")).exists():
            missing.append(t + ".tgz"); ok = False
    with open(d / "tasks.jsonl", "w") as f:
        for t in ts:
            f.write(json.dumps(rows[t]) + "\n")
    if ok:
        manifest[name] = {"tasks": ts, "image": "swebench-sandbox:official", "repo": rows[ts[0]]["repo"]}
json.dump(manifest, open(ENVS / "manifest.json", "w"), indent=1)
(P / "task_lists/ood58.txt").write_text("\n".join(t for m in manifest.values() for t in m["tasks"]) + "\n")
print("%d folders, %d tasks ready; missing files: %d %s" % (len(manifest), sum(len(m["tasks"]) for m in manifest.values()), len(missing), missing[:5]))
