#!/usr/bin/env python3
"""The live picker's decision replayed on pairs with a known answer: its real prompt and tool flow (pick.py's output
shows the two patches, the next call should be `choose N`), with the pair's patches put into that output.
usage: replay_picker.py <pairs.json> [--port 8003] [--samples 3] [--next "<replacement for the [next: ...] line>"] [--swap]"""
import collections, concurrent.futures as cf, glob, json, re, sys
from pathlib import Path
P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A, replay as RP  # noqa: E402

opt = lambda n, d: type(d)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else d
port, N, NEXT, SWAP = opt("--port", 8003), opt("--samples", 3), opt("--next", ""), "--swap" in sys.argv
pairs = [r for r in json.loads((P / sys.argv[1]).read_text()) if r["ok_chosen"] != r["ok_other"]]
SUB = P / "submissions/v24f_e4b"
tools = [t for t in RP.TOOLS if t["function"]["name"] in ("run_command", "submit_patch", "list_skills", "load_skill", "load_skill_resource", "run_skill_script")]
LAST = ("[next: decide which patch fixes the issue correctly (compare what each one changes with what the issue "
        "asks for), then run_command with command choose 1 or choose 2]")
templates = {}
for run in ("v24f_e4b_fixed129_r1", "v24f_e4b_fixed129_r3", "v24f_e4b_fixed129_r2", "v24e_e4b_fixed129_r1", "v24e_e4b_fixed129_r2"):
    for p in glob.glob(str(P / "results" / run / "groups/*/traces/trace_*.json")):
        t = p.split("trace_")[1][:-5]
        if t in templates or t not in {r["task"] for r in pairs}:
            continue
        ev = A.load(p)
        i = next((i for i, e in enumerate(ev) if e.kind == "call" and e.author == "picker" and e.tool == "run_skill_script" and e.peer is not None
                  and "stdout" in (e.peer.content or "")), None)
        if i is not None:
            templates[t] = [e for e in ev[:i + 1] if e.author == "picker" or e.kind in ("final", "text")][-6:]


def one(r):
    ev = templates.get(r["task"])
    if ev is None:
        return None
    pa = r["patches"][::-1] if SWAP else r["patches"]
    good = (1 if r["ok_chosen"] else 2) if r["chosen"] == 1 else (2 if r["ok_chosen"] else 1)
    if SWAP:
        good = 3 - good
    strip = lambda p: "\n".join(l for l in p.splitlines() if not l.startswith(("index ", "diff --git ")))
    text = ("The two attempts changed the code differently. Exactly one patch can be submitted.\n\n=== Patch 1 ===\n%s\n\n=== Patch 2 ===\n%s\n\n%s\n"
            % (strip(pa[0]), strip(pa[1]), NEXT or LAST))
    last = ev[-1]

    def fix(e, c):
        if e is not last:
            return c
        try:
            j = json.loads(c)
            j["stdout"] = text
            return json.dumps(j)
        except ValueError:
            return text
    system = 'You are an agent. Your internal name is "picker".\n\n' + RP.fill((SUB / "sub_agents/picker.md").read_text(), r["task"])
    msgs = RP.messages(None, r["task"], ev, last, agent="picker", system=system, edit_result=fix)
    got = []
    for _ in range(N):
        a = RP.ask(msgs, port=port, extra={"tools": tools})
        m = None
        for name, args in a.get("calls") or []:
            m = re.search(r"choose\s+([12])", str(args.get("command", ""))) if name == "run_command" else None
            if m:
                break
        got.append(int(m.group(1)) if m else 0)
    return good, got


with cf.ThreadPoolExecutor(6) as ex:
    res = [x for x in ex.map(one, pairs) if x]
n = sum(len(g) for _, g in res)
right = sum(sum(x == good for x in g) for good, g in res)
none = sum(sum(x == 0 for x in g) for _, g in res)
maj = sum(max(set(g), key=g.count) == good for good, g in res)
print("%s | %d pairs with a template of %d | samples right %d of %d = %.0f%% (no choose call: %d) | majority right %d of %d = %.0f%%" % (
    sys.argv[1].split("/")[-1], len(res), len(pairs), right, n, 100 * right / n, none, maj, len(res), 100 * maj / len(res)))
g1 = [(good, g) for good, g in res if good == 1]
g2 = [(good, g) for good, g in res if good == 2]
print("   chose patch 1 in %.0f%% of samples | right when the good patch is shown first: %.0f%% (%d pairs), second: %.0f%% (%d pairs)" % (
    100 * sum(sum(x == 1 for x in g) for _, g in res) / n, 100 * sum(sum(x == 1 for x in g) for _, g in g1) / max(1, 3 * len(g1)), len(g1),
    100 * sum(sum(x == 2 for x in g) for _, g in g2) / max(1, 3 * len(g2)), len(g2)))
