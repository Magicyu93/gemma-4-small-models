"""Smoke test of a submission's swe.py inside the real agent container (via run_folders.py --mode probe).
usage: swe_smoke.py <swe.py> <out dir> <set: gold|results/<run>> <task> [<probe.py>]
Writes <out>/patches/<task>.patch and <out>/check.py; run with run.sh <out> <task>. The check installs swe.py like
setup.py does (fix mode, 8 min), writes the probe if given, and prints the output of tests, pytest <missing file>,
probe and review on the patched working tree."""
import base64, json, os, sys
P = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
swe, out, which, task = sys.argv[1:5]
probe = open(sys.argv[5]).read() if len(sys.argv) > 5 else ""
os.makedirs(out + "/patches", exist_ok=True)
t = next(json.loads(l) for l in open(P + "/competition_data/tasks.jsonl") if json.loads(l)["instance_id"] == task)
patch = t["patch"] if which == "gold" else open(os.path.join(P, which, "patches", task + ".patch")).read()
open(f"{out}/patches/{task}.patch", "w").write(patch if patch.endswith("\n") else patch + "\n")
open(out + "/ids.txt", "w").write(task + "\n")
B = lambda s: base64.b64encode(s.encode()).decode()
open(out + "/check.py", "w").write(f'''import base64, json, os, subprocess, time
os.makedirs("/usr/local/lib/swe", exist_ok=True); os.makedirs("/tmp/swe", exist_ok=True)
open("/usr/local/lib/swe/swe.py", "w").write(base64.b64decode("{B(open(swe).read())}").decode())
json.dump({{"minutes": 8, "mode": "fix"}}, open("/usr/local/lib/swe/config.json", "w"))
open("/tmp/swe/start", "w").write(str(time.time()))
probe = base64.b64decode("{B(probe)}").decode()
if probe:
    open("/tmp/probe.py", "w").write(probe)
for cmd in (["tests"], ["pytest", "tests/does_not_exist.py"], ["probe"], ["review"]):
    print("\\n######## $ " + " ".join(cmd))
    r = subprocess.run(["python3", "-I", "-B", "/usr/local/lib/swe/swe.py"] + cmd, cwd="/workspace",
                       capture_output=True, text=True, timeout=200)
    print(r.stdout[-3500:], r.stderr[-800:])
''')
print("built", out)
