#!/usr/bin/env python3
"""Which observable property of an attempt tells the good patch from the bad one? Uses results/replay/pairs.json
(both candidates of each picker pair graded for real) and the traces. For every pair with exactly one good patch,
each rule either prefers one patch or abstains; prints how often the preferred one is the good one.
usage: pair_features.py [--dump]"""
import collections
import json
import re
import sys
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import atif_events as A  # noqa: E402

pairs = json.loads((P / "results/replay/pairs.json").read_text())
statements = {json.loads(l)["instance_id"]: json.loads(l)["problem_statement"] for l in open(P / "competition_data/tasks.jsonl")}


def trace(run, task):
    for base in (P / "results" / run, P / "results/bench24" / run):
        for p in list(base.glob("traces/trace_%s.json" % task)) + list(base.glob("groups/*/traces/trace_%s.json" % task)):
            return A.load(p)
    return None


def feats(ev, k, patch, task):
    a = "attempt_" + k
    calls = [e for e in ev if e.kind == "call" and e.author.startswith(a) and e.author[len(a):] in ("", "b", "c") and e.peer is not None]
    out = lambda e: (e.peer.content or "")
    cmd = lambda e: str(e.args.get("command", "")).split("&&")[-1].strip() if e.tool == "run_command" else ""
    edits = [e for e in calls if e.tool == "edit_file"]
    ok = [e for e in edits if e.peer.result_json().get("status") == "ok"]
    finals = [e for e in ev if e.kind in ("final", "text") and e.author == a]
    done = bool(finals) and (finals[-1].content or "").strip().strip(".").upper() == "DONE"
    tests = [e for e in calls if cmd(e).split(" ")[0] in ("tests", "pytest")]
    after = [e for e in tests if ok and e.t > ok[-1].t]              # test runs after the last landed edit
    last_test = out(after[-1]) if after else ""
    reviews = [e for e in calls if cmd(e).split(" ")[0] == "review"]
    add = [l[1:] for l in patch.splitlines() if l.startswith("+") and not l.startswith("+++")]
    rem = [l[1:] for l in patch.splitlines() if l.startswith("-") and not l.startswith("---")]
    files = re.findall(r"^\+\+\+ b/(\S+)", patch, re.M)
    words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", statements.get(task, "")))
    added_words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", "\n".join(add)))
    return dict(
        done=done, end_t=round(finals[-1].t) if finals else 9999, calls=len(calls), ok_edits=len(ok), bad_edits=len(edits) - len(ok),
        tests_after=len(after), test_pass=("PASSED" in last_test or "No new failures" in last_test) if after else None,
        test_newfail="NEW FAILURES" in last_test if after else None,
        reviewed=bool(reviews), review_flags=any("FLAG" in out(e) for e in reviews[-1:]),
        repro=any(cmd(e).split(" ")[0] == "repro" for e in calls),
        size=len(add) + len(rem), added=len(add), removed=len(rem), files=len(files), hunks=patch.count("\n@@ "),
        comment_lines=sum(1 for l in add if l.strip().startswith("#")),
        new_file=patch.count("--- /dev/null"), first_edit_t=round(ok[0].t) if ok else 9999,
        overlap=len(words & added_words), views=sum(1 for e in calls if cmd(e).split(" ")[0] == "view"),
        searches=sum(1 for e in calls if cmd(e).split(" ")[0] in ("search", "grep")))


rows = []
for r in pairs:
    ev = trace(r["run"], r["task"])
    if ev is None:
        continue
    f = [feats(ev, "1", r["patches"][0], r["task"]), feats(ev, "2", r["patches"][1], r["task"])]
    okv = [None, None]
    okv[r["chosen"] - 1], okv[2 - r["chosen"]] = r["ok_chosen"], r["ok_other"]
    rows.append(dict(run=r["run"], task=r["task"], chosen=r["chosen"], ok=okv, f=f))
mixed = [r for r in rows if r["ok"][0] != r["ok"][1]]
print("%d pairs with traces; both good %d, neither %d, exactly one good %d (in %d tasks)" % (
    len(rows), sum(r["ok"][0] and r["ok"][1] for r in rows), sum(not (r["ok"][0] or r["ok"][1]) for r in rows), len(mixed), len({r["task"] for r in mixed})))
print("the picker's own choice was the good one in %d of %d" % (sum(r["ok"][r["chosen"] - 1] for r in mixed), len(mixed)))


def rule(name, key, prefer_low=True):
    """prefers the patch with the lower (or higher) value; abstains on ties"""
    right = wrong = 0
    for r in mixed:
        a, b = key(r["f"][0]), key(r["f"][1])
        if a is None or b is None or a == b:
            continue
        pick = 0 if (a < b) == prefer_low else 1
        if r["ok"][pick]:
            right += 1
        else:
            wrong += 1
    n = right + wrong
    print("  %-46s decides %2d of %d | right %2d wrong %2d%s" % (name, n, len(mixed), right, wrong, "  = %.0f%%" % (100 * right / n) if n else ""))


rule("patch 1 (attempt 1)", lambda f: 0, True)
for name, key, low in [
    ("smaller patch (changed lines)", lambda f: f["size"], True),
    ("fewer added lines", lambda f: f["added"], True),
    ("fewer removed lines", lambda f: f["removed"], True),
    ("fewer files", lambda f: f["files"], True),
    ("fewer hunks", lambda f: f["hunks"], True),
    ("no new file", lambda f: f["new_file"], True),
    ("fewer comment lines added", lambda f: f["comment_lines"], True),
    ("finished first", lambda f: f["end_t"], True),
    ("first landed edit earlier", lambda f: f["first_edit_t"], True),
    ("fewer calls", lambda f: f["calls"], True),
    ("fewer landed edits", lambda f: f["ok_edits"], True),
    ("fewer failed edits", lambda f: f["bad_edits"], True),
    ("replied DONE", lambda f: f["done"], False),
    ("ran tests after its last edit", lambda f: f["tests_after"] > 0, False),
    ("last test run without new failures", lambda f: f["test_pass"], False),
    ("no NEW FAILURES in last test run", lambda f: f["test_newfail"], True),
    ("reviewed", lambda f: f["reviewed"], False),
    ("review without flags", lambda f: f["review_flags"], True),
    ("ran the issue's example (repro)", lambda f: f["repro"], False),
    ("more issue words in added lines", lambda f: f["overlap"], False),
    ("more views", lambda f: f["views"], False),
    ("more searches", lambda f: f["searches"], False),
]:
    rule(name, key, low)
if "--dump" in sys.argv:
    for r in mixed:
        g = 0 if r["ok"][0] else 1
        fg, fb = r["f"][g], r["f"][1 - g]
        print("%-26s %-14s good=%d chosen=%d | good: size %d end %s edits %d/%d tests %s | bad: size %d end %s edits %d/%d tests %s" % (
            r["run"][:26], r["task"], g + 1, r["chosen"], fg["size"], fg["end_t"], fg["ok_edits"], fg["bad_edits"], fg["test_pass"],
            fb["size"], fb["end_t"], fb["ok_edits"], fb["bad_edits"], fb["test_pass"]))
