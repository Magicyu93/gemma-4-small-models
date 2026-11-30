"""Build one data dir per custom-harness env image: tasks.jsonl (its tasks), wheels/ (the image's exact
package versions as wheels, minus the repo's own package and pip/setuptools/wheel), sandbox -> official."""
import json, os, re, sys
from pathlib import Path
S = Path(sys.argv[1]); P = Path(sys.argv[2])  # scratch tv dir, project dir
norm = lambda n: re.sub(r"[-_.]+", "_", n).lower()
cache = {}
for w in (S / "wheelcache").glob("*.whl"):
    name, ver = w.name.split("-")[:2]
    cache[(norm(name), ver)] = w
tasks = {json.loads(l)["instance_id"]: l for l in open(P / "competition_data/tasks.jsonl") if l.strip()}
gv = [json.loads(l) for l in open(P.parent / "gemma-4-developer-agent/harness/gold_validation.jsonl") if l.strip()]
groups = {}
for r in gv:
    groups.setdefault(r["image"], []).append(r["instance_id"])
missing = set()
for image, ids in groups.items():
    tag = image.split(":")[1]
    d = S / "envs" / tag
    (d / "wheels").mkdir(parents=True, exist_ok=True)
    for old in (d / "wheels").iterdir():
        old.unlink()
    (d / "tasks.jsonl").write_text("".join(tasks[i] if tasks[i].endswith("\n") else tasks[i] + "\n" for i in ids))
    if not (d / "sandbox").exists():
        (d / "sandbox").symlink_to(P / "competition_data/sandbox")
    own = norm(tag.split("-")[0])
    for line in (S / "freeze" / f"{tag}.txt").read_text().splitlines():
        if "==" not in line:
            continue
        name, ver = line.split("==", 1)
        if norm(name) in {own, "pip", "setuptools", "wheel"}:
            continue
        w = cache.get((norm(name), ver))
        if w is None:
            missing.add(line); continue
        (d / "wheels" / w.name).symlink_to(w)
print(len(groups), "env dirs;", "missing wheels:", sorted(missing))
