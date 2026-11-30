"""Signal bench inputs. usage: build.py <swe.py> <set> <out dir>
  <set> = gold | results/<run>   (agent patches from <run>/patches; empty patches are skipped)
Writes <out>/patches/<task>.patch, <out>/check.py (signal_check.py with the given swe.py embedded) and
<out>/ids.txt (the task ids to run)."""
import base64, json, os, sys
P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
swe, which, out = sys.argv[1:4]
os.makedirs(out + "/patches", exist_ok=True)
tmpl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "signal_check.py")).read()
open(out + "/check.py", "w").write(tmpl.replace("@@SWE_B64@@", base64.b64encode(open(swe, "rb").read()).decode()))
tasks = [json.loads(l) for l in open(P + "/competition_data/tasks.jsonl")]
ids = []
for t in tasks:
    tid = t["instance_id"]
    if which == "gold":
        patch = t["patch"]
    else:
        f = os.path.join(P, which, "patches", tid + ".patch")
        patch = open(f, errors="replace").read() if os.path.isfile(f) else ""
    if not patch.strip():
        continue
    open(f"{out}/patches/{tid}.patch", "w").write(patch if patch.endswith("\n") else patch + "\n")
    ids.append(tid)
open(out + "/ids.txt", "w").write("\n".join(ids) + "\n")
print(f"{len(ids)} patches -> {out}")
