#!/usr/bin/env python3
"""Fetch what the gradable cp313 tasks of the public Kaggle dataset ozgung/g4-oodc need (snapshots + their wheels)
into ood_data/g4-oodc. Run with: uvx --from 'kaggle>=1.7' --with six python scripts/ood/fetch_oodc.py
Downloaded files are data only: nothing from the dataset is executed."""
import json, os, sys, zipfile
from pathlib import Path
from kaggle.api.kaggle_api_extended import KaggleApi

BASE = Path(__file__).resolve().parents[2] / "ood_data/g4-oodc"
sel = json.load(open(BASE / "gradable_cp313.json"))
man = json.load(open(BASE / "wheels/x86_64-cp313/manifest.json"))
sizes = dict(json.load(open(BASE / "file_list.json")))
want = ["snapshots/%s.tgz" % t for t in sel["tasks"]]
want += sorted({"wheels/house/" + w for k in set(sel["manifest_key"].values()) for w in man[k]})
api = KaggleApi(); api.authenticate()
done = fail = 0
for i, f in enumerate(want):
    dst = BASE / f
    if dst.exists() and dst.stat().st_size == sizes.get(f, -1):
        done += 1
        continue
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        api.dataset_download_file("ozgung/g4-oodc", f, path=str(dst.parent), force=True, quiet=True)
        z = dst.parent / (dst.name + ".zip")
        if z.exists():                                   # some files arrive zipped
            with zipfile.ZipFile(z) as zf:
                zf.extract(dst.name, dst.parent)
            z.unlink()
        # the client may keep the dataset path under the target folder
        nested = dst.parent / f
        if nested.exists() and not dst.exists():
            nested.rename(dst)
        if dst.exists():
            done += 1
        else:
            fail += 1; print("missing after download:", f, flush=True)
    except Exception as exc:
        fail += 1; print("failed:", f, str(exc)[:120], flush=True)
    if i % 50 == 0:
        print("%d of %d (ok %d, failed %d)" % (i + 1, len(want), done, fail), flush=True)
print("finished: ok %d, failed %d of %d" % (done, fail, len(want)))
