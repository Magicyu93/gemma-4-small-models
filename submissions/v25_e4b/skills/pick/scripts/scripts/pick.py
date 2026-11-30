"""v24 picker: installs swe.py (in case no attempt did) and the `choose` command, then runs `swe.py pick`, which
compares the patches of the two attempts (/workspace/w1, /workspace/w2) and either puts one into /workspace or shows
both and asks for `choose 1` / `choose 2`. Run with run_skill_script (skill_name scripts, file_path scripts/pick.py)."""
import os
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = "/usr/local/lib/swe"
SUBMIT = "[next: call submit_patch now]"


def main():
    os.makedirs(LIB, exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "swe.py"), os.path.join(LIB, "swe.py"))
    dest = "/usr/local/bin/choose"
    with open(dest, "w") as f:
        f.write('#!/bin/sh\nexec python3 -I -B %s/swe.py choose "$@"\n' % LIB)
    os.chmod(dest, 0o755)
    r = subprocess.run(["python3", "-I", "-B", os.path.join(LIB, "swe.py"), "pick"], capture_output=True, text=True,
                       timeout=120, cwd="/workspace")
    out = (r.stdout or "").rstrip("\n")
    print(out if out else "The patches could not be compared (%s); /workspace holds the current patch.\n%s"
          % ((r.stderr or "").strip()[-200:], SUBMIT))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("The patches could not be compared (%s: %s); /workspace holds the current patch." % (
            type(exc).__name__, str(exc)[:120]))
        print(SUBMIT)
