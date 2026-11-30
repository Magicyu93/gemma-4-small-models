#!/usr/bin/env python3
"""A renamed copy of the bench24 tasks: the project's name is replaced everywhere (package folder, imports, class
names, tests, docs, the task statement and both patches), so the code is the same but no longer carries the name of
a well-known library. Purpose: does the model lean on knowing fastapi, rich and requests? The hidden test's
repositories are private ones it cannot know.

    rich     -> glint     (also Rich -> Glint, RICH -> GLINT, inside identifiers too: __rich_console__ -> __glint_console__)
    fastapi  -> swiftapi  (also FastAPI -> SwiftAPI, FASTAPI -> SWIFTAPI)
    requests -> fetchlib  (whole word only, lower case: the word is also part of other libraries' names)

Output: local_env/layout_rename/{envs,snapshots}, in the layout scripts/local_env/run_folders.py takes through
SWE_ENVS_DIR and SWE_SNAPSHOTS_DIR. Validate with MODE=gold and MODE=empty before use.
usage: python3 -B scripts/layout/make_rename_set.py"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

P = Path(__file__).resolve().parents[2]
OUT = P / "local_env/layout_rename"
TASKS = ("fastapi_11194 fastapi_14301 fastapi_14303 fastapi_14372 fastapi_14455 fastapi_14458 fastapi_14463 fastapi_14492 "
         "fastapi_14786 fastapi_14794 fastapi_9425 rich_3006 requests_6644 requests_7205 requests_7309 requests_7315 "
         "requests_7427 rich_2725 rich_3454 rich_3468 rich_3518 rich_3882 rich_3905 rich_4077").split()
RULES = {
    "rich": [(re.compile("rich"), "glint"), (re.compile("Rich"), "Glint"), (re.compile("RICH"), "GLINT")],
    "fastapi": [(re.compile("fastapi"), "swiftapi"), (re.compile("FastAPI"), "SwiftAPI"), (re.compile("FASTAPI"), "SWIFTAPI"),
                (re.compile("Fastapi"), "Swiftapi")],
    "requests": [(re.compile(r"\brequests\b"), "fetchlib")],
}


def rename(text, rules):
    for rx, new in rules:
        text = rx.sub(new, text)
    return text


def rewrite_tree(root, rules):
    """Contents first, then file and folder names, deepest first. .git is left alone."""
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for f in files:
            p = os.path.join(dirpath, f)
            if os.path.islink(p):
                continue
            try:
                raw = open(p, "rb").read()
                text = raw.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            new = rename(text, rules)
            if new != text:
                mode = os.stat(p).st_mode
                with open(p, "wb") as out:
                    out.write(new.encode("utf-8"))
                os.chmod(p, mode)
    for dirpath, dirs, files in os.walk(root, topdown=False):
        if ".git" in Path(dirpath).relative_to(root).parts:
            continue
        for name in files + [d for d in dirs if d != ".git"]:
            new = rename(name, rules)
            if new != name:
                os.rename(os.path.join(dirpath, name), os.path.join(dirpath, new))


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
            rules = RULES[r["instance_id"].split("_")[0]]
            for k in ("patch", "test_patch", "problem_statement", "hints_text"):
                if isinstance(r.get(k), str):
                    r[k] = rename(r[k], rules)
            f.write(json.dumps(r) + "\n")
            snap = OUT / "snapshots" / (r["instance_id"] + ".tgz")
            if not snap.exists():
                snap.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=str(OUT)) as tmp:
                    subprocess.run(["tar", "-xzf", str(P / "competition_data/snapshots" / (r["instance_id"] + ".tgz")), "-C", tmp], check=True)
                    rewrite_tree(tmp, rules)
                    subprocess.run(["tar", "-czf", str(snap), "-C", tmp, "."], check=True)
    new_manifest[name] = dict(m, tasks=sel)
json.dump(new_manifest, open(OUT / "envs/manifest.json", "w"), indent=1)
print("folders %d, tasks %d, snapshots %d" % (len(new_manifest), sum(len(m["tasks"]) for m in new_manifest.values()),
                                              len(list((OUT / "snapshots").glob("*.tgz")))))
