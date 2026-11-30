import os, subprocess
ENV = dict(os.environ, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1", COLUMNS="100", TERM="dumb", NO_COLOR="1")
def sh(cmd, cwd, env=None, t=90):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t, cwd=cwd, env=env or ENV)
        return r.returncode, (r.stdout + r.stderr)
    except subprocess.TimeoutExpired:
        return 124, "[timed out]"
os.makedirs("/tmp/pp_cwd", exist_ok=True)
for k in (1, 2):
    copy = "/tmp/pp%d" % k
    sh("rm -rf %s && mkdir -p %s && git archive HEAD | tar -x -C %s" % (copy, copy, copy), "/workspace")
    arc, aout = sh("git apply --whitespace=nowarn /workspace/_pp/patch%d.diff" % k, copy)
    path = ":".join(([copy + "/src"] if os.path.isdir(copy + "/src") else []) + [copy])
    rc, out = sh("timeout 40 python3 -s /workspace/_pp/script.py", "/tmp/pp_cwd", dict(ENV, PYTHONPATH=path), 50)
    out = out.replace(copy, "/repo")
    print("=====OUT%d (apply %d, rc %d)\n%s" % (k, arc, rc, out[-4000:].strip()))
print("=====END")
