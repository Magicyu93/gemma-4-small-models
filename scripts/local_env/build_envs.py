"""Build local_env/envs/: one data folder per distinct dependency set, for running the official, unmodified
swegemma harness with corrected dependencies (local evaluation only).

swegemma takes the wheels from <folder of --tasks>/wheels and keeps the newest version of each package, in both the
agent and the grading container. Each folder here holds exactly one version per package, so "newest" is the right one:

  local_env/envs/<repo>-<hash>/
    tasks.jsonl   the folder's task lines from competition_data/tasks.jsonl, unchanged
    wheels/       symlinks: competition_data/wheels (shipped) + local_env/extra_wheels (only where needed)
    sandbox  ->   competition_data/sandbox (official setup.py, untouched)
    graphs, embeddings -> competition_data/ (for the code-graph tools)

Per package, for the task's dependency group (local_env/task_groups.json -> results/task_validity/env_freezes/):
  - the repo's own package is left out (its installed copy would hide /workspace for requests/httpx);
  - wanted version = local_env/extras.json task override, else the group's frozen version;
  - shipped package: the wanted version if shipped, else the closest shipped version below it, else the lowest;
    packages the group doesn't list: newest shipped (as stock);
  - extra wheels: used only for a package the group lists or the task overrides, and only in the wanted version
    (or the closest extra below it when nothing is shipped).
Folders with identical wheel sets are merged. Writes local_env/envs/manifest.json.

usage: python scripts/local_env/build_envs.py
"""
import collections
import hashlib
import json
import re
import shutil
from pathlib import Path

from packaging.version import InvalidVersion, Version

P = Path(__file__).resolve().parents[2]
LE = P / "local_env"
OUT = LE / "envs"
FREEZES = P / "results/task_validity/env_freezes"


def norm(n):
    return re.sub(r"[-_.]+", "_", n).lower()


def ver(v):
    try:
        return Version(v)
    except InvalidVersion:
        return Version("0")


def index(d):
    """pkg -> {version: wheel}, only wheels the harness accepts on Python 3.13 (others it silently skips)."""
    out = collections.defaultdict(dict)
    for f in sorted(d.glob("*.whl")):
        if not py313_ok(f.name):
            continue
        n, v = f.name.split("-")[:2]
        out[norm(n)][v] = f
    return out


def py313_ok(name):
    """Same rule as swegemma's container_setup._is_wheel_compatible_py313."""
    parts = name[:-4].split("-")
    if len(parts) < 5:
        return False
    py_tag, abi_tag = parts[-3], parts[-2]
    old = ("cp38", "cp39", "cp310", "cp311", "cp312")
    if abi_tag in old and py_tag in old:
        return False
    return abi_tag == "none" or "abi3" in abi_tag or "cp313" in py_tag


def closest_below(vers, want):
    below = [x for x in vers if ver(x) <= ver(want)]
    return max(below, key=ver) if below else min(vers, key=ver)


def main():
    shipped = index(P / "competition_data/wheels")
    extra = index(LE / "extra_wheels")
    cfg = json.loads((LE / "extras.json").read_text())
    overrides = {t: {norm(k): v for k, v in o.items()} for t, o in cfg["task_overrides"].items()}
    images = cfg.get("images", {})
    task_group = json.loads((LE / "task_groups.json").read_text())
    lines = {}
    for line in open(P / "competition_data/tasks.jsonl"):
        if line.strip():
            lines[json.loads(line)["instance_id"]] = line if line.endswith("\n") else line + "\n"
    missing = sorted(set(lines) - set(task_group))
    if missing:
        raise SystemExit(f"tasks without a dependency group: {missing}")

    freeze_cache = {}

    def frozen(tag):
        if tag not in freeze_cache:
            need = {}
            for line in open(FREEZES / f"{tag}.txt"):
                if "==" in line:
                    n, v = line.strip().split("==", 1)
                    need[norm(n)] = v
            freeze_cache[tag] = need
        return freeze_cache[tag]

    folders = {}
    for tid in lines:
        tag = task_group[tid]
        own = norm(tag.split("-")[0])
        want_map = dict(frozen(tag))
        want_map.update(overrides.get(tid, {}))
        picked = []
        for pkg in sorted(set(shipped) | set(extra)):
            if pkg == own or pkg in ("pip", "setuptools", "wheel"):
                continue
            want = want_map.get(pkg)
            s, e = shipped.get(pkg, {}), extra.get(pkg, {})
            if want and want in s:
                picked.append(s[want])
            elif want and want in e:
                picked.append(e[want])
            elif s:
                picked.append(s[closest_below(s, want)] if want else s[max(s, key=ver)])
            elif e and want:
                picked.append(e[closest_below(e, want)])
        key = hashlib.md5("\n".join(sorted(p.name for p in picked)).encode()).hexdigest()[:10]
        f = folders.setdefault(key, {"wheels": picked, "tasks": [], "repos": set()})
        f["tasks"].append(tid)
        f["repos"].add(own)

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    manifest = {}
    for key, f in sorted(folders.items(), key=lambda kv: (-len(kv[1]["tasks"]), kv[0])):
        repo = "_".join(sorted(f["repos"]))
        name = f"{repo}-{key}"
        d = OUT / name
        (d / "wheels").mkdir(parents=True)
        for w in f["wheels"]:
            (d / "wheels" / w.name).symlink_to(Path("../../../..") / w.relative_to(P))
        (d / "tasks.jsonl").write_text("".join(lines[t] for t in f["tasks"]))
        (d / "sandbox").symlink_to(Path("../../../competition_data/sandbox"))
        # code-graph tools (get_code_neighbors, search_similar_code, ...) read these from next to tasks.jsonl
        # (swegemma config.py: tasks_parent / 'graphs' and / 'embeddings')
        for data in ("graphs", "embeddings"):
            (d / data).symlink_to(Path("../../../competition_data") / data)
        sel = {norm(w.name.split("-")[0]): w.name.split("-")[1] for w in f["wheels"]}
        extras_used = sorted(f"{norm(w.name.split('-')[0])}=={w.name.split('-')[1]}" for w in f["wheels"]
                             if w.parent == LE / "extra_wheels")
        manifest[name] = {
            "tasks": sorted(f["tasks"]),
            "image": images.get(repo, "swebench-sandbox:official"),
            "versions": {k: sel.get(k) for k in ("starlette", "pydantic", "pygments", "markdown_it_py")},
            "extra_wheels": extras_used,
        }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"{len(lines)} tasks -> {len(folders)} folders in {OUT.relative_to(P)}")
    for name, m in manifest.items():
        v = m["versions"]
        print(f"  {name}: {len(m['tasks']):3d} tasks | starlette {v['starlette']} pygments {v['pygments']}"
              f" | extras: {', '.join(m['extra_wheels']) or '-'}")


if __name__ == "__main__":
    main()
