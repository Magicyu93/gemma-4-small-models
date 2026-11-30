"""gold patch + .repro_probe/test_exp.py (explorer's last version) + test_fin.py (last version in the trace)."""
import json, os, sys
from common import *
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
def new_file(path, text):
    lines = text.splitlines()
    return ("diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n" % (path, path, path, len(lines))
            + "".join("+" + l + "\n" for l in lines))
n = same = 0; meta = {}
for t, steps in walk("v13"):
    w = writes(steps, RUNS["v13"][1])
    if not w: continue
    exp = [x for x in w if x[1] == "explorer"]
    g = TASKS[t]["patch"]; g = g if g.endswith("\n") else g + "\n"
    files = {"fin": w[-1][3]}
    if exp: files["exp"] = exp[-1][3]
    files = {k: v for k, v in files.items() if v.strip()}
    if not files: continue
    open(os.path.join(out, t + ".patch"), "w").write(g + "".join(new_file(".repro_probe/test_%s.py" % k, v) for k, v in sorted(files.items())))
    meta[t] = {"n_versions": len(w), "n_explorer": len(exp), "same": files.get("exp") == files.get("fin")}
    n += 1; same += meta[t]["same"]
json.dump(meta, open(os.path.join(out, "_meta.json"), "w"), indent=1)
print("patches", n, "explorer==final", same)
