#!/usr/bin/env python3
"""Would the agent use a line-range replace command when edit_file keeps failing? Decision points: a real `view` that
follows two or more failed edit_file calls in a row; the view's last (bracket) line is replaced by a hint to the
command `setlines FILE START END <<'EOF' ... EOF`. Counts what the next call is.
usage: replay_setlines.py <run dir> [--port 8001] [--max 24] [--samples 3] [--variant asis|hint]"""
import collections, concurrent.futures as cf, glob, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

d = sys.argv[1]
opt = lambda n, dflt: type(dflt)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else dflt
port, MAX, N, variant = opt("--port", 8001), opt("--max", 24), opt("--samples", 3), opt("--variant", "hint")
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "edit_file", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]
cases = []
for p in sorted(glob.glob(d + "/groups/*/traces/trace_*.json")):
    t = p.split("trace_")[1][:-5]
    ev = A.load(p)
    for a in ("attempt_1", "attempt_2"):
        mine = [e for e in ev if e.author == a and e.kind in ("call", "final", "text")]
        streak = 0
        for i, e in enumerate(mine):
            if e.kind != "call" or e.peer is None:
                continue
            if e.tool == "edit_file":
                streak = streak + 1 if e.peer.result_json().get("status") != "ok" else 0
                continue
            cmd = str(e.args.get("command", "")).split("&&")[-1].strip()
            m = re.match(r"view\s+(\S+)\s+(\d+)\s+(\d+)", cmd)
            out = e.peer.result_json().get("stdout") or ""
            if streak >= 2 and m and int(m.group(3)) - int(m.group(2)) <= 40 and "exact file text" in out:
                cases.append((t, a, mine[:i + 1], m.group(1), int(m.group(2)), int(m.group(3))))
                break
step = max(1, len(cases) // MAX)
cases = cases[::step][:MAX]
print("%d decisions (a view after 2+ failed edits), variant %s, %d samples each" % (len(cases), variant, N), flush=True)


def one(job):
    t, a, mine, path, s0, s1 = job
    k = a[-1]
    last = mine[-1]
    system = (Path(d) / "submission_snapshot/sub_agents" / ("attempt_%s.md" % k)).read_text()
    system = 'You are an agent. Your internal name is "%s".\n\n' % a + RP.fill(system, t)
    hint = ("[edit_file did not apply here. Replace whole lines by their numbers instead: run_command with command "
            "cd w%s && setlines %s FIRST LAST <<'EOF' then the new lines, then EOF. FIRST and LAST are the numbers of the first and "
            "last line to replace; the text above starts at line %d]" % (k, path if path.startswith("w") else "w%s/%s" % (k, path), s0))

    def fix(e, c):
        if e is not last or variant != "hint":
            return c
        j = json.loads(c)
        lines = (j.get("stdout") or "").rstrip("\n").split("\n")
        if lines and lines[-1].startswith("["):
            lines = lines[:-1]
        j["stdout"] = "\n".join(lines + [hint]) + "\n"
        return json.dumps(j)
    msgs = RP.messages(None, t, mine, last, agent=a, system=system, edit_result=fix)
    out = []
    for _ in range(N):
        r = RP.ask(msgs, port=port, extra={"tools": tools})
        if r.get("err") or not r["calls"]:
            out.append("error" if r.get("err") else "text")
            continue
        name, args = r["calls"][0]
        if name != "run_command":
            out.append(name)
            continue
        cmd = str(args.get("command", ""))
        m = re.search(r"setlines\s+(\S+)\s+(\d+)\s+(\d+)\s*<<\s*'?EOF'?\n(.*)\nEOF\s*$", cmd, re.S)
        if m:
            f, l = int(m.group(2)), int(m.group(3))
            out.append("setlines, lines inside the viewed range" if s0 <= f <= l <= s1 else "setlines, lines outside the viewed range")
        elif "setlines" in cmd:
            out.append("setlines, malformed")
        else:
            out.append("run_command:" + cmd.split("&&")[-1].strip().split(" ")[0])
    return out


tot = collections.Counter()
with cf.ThreadPoolExecutor(4) as ex:
    for res in ex.map(one, cases):
        tot.update(res)
print(variant, dict(tot.most_common()))
