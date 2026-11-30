#!/usr/bin/env python3
"""Offline test of an execution-based picker on the graded picker pairs with exactly one good patch
(results/replay/pairs.json): the model writes a short script for the behaviour in the issue, the script runs under
each of the two patches, and the model picks a patch seeing both outputs. Compared with picking without outputs.

  compare_study.py write [--port 8001] [--tag a]   scripts from the model -> results/replay/compare/<tag>/ + batches
  (then compare_study.sh runs the batches in containers)
  compare_study.py judge [--port 8001] [--tag a] [--samples 3]
"""
import collections, concurrent.futures as cf, json, re, sys, urllib.request
from pathlib import Path

P = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(P / "scripts/eval"))
import replay as R  # noqa: E402

opt = lambda n, d: type(d)(sys.argv[sys.argv.index(n) + 1]) if n in sys.argv else d
PORT, TAG, N = opt("--port", 8001), opt("--tag", "a"), opt("--samples", 3)
OUT = P / "results/replay/compare" / TAG
statements = {json.loads(l)["instance_id"]: json.loads(l)["problem_statement"] for l in open(P / "competition_data/tasks.jsonl")}
pairs = [r for r in json.loads((P / opt("--pairs", "results/replay/pairs.json")).read_text()) if r["ok_chosen"] != r["ok_other"]]
for i, r in enumerate(pairs):
    r["i"] = i
    r["good"] = r["chosen"] if r["ok_chosen"] else 3 - r["chosen"]


def ask(system, user, temperature=0.2):
    body = {"model": R.MODEL, "temperature": temperature, "top_p": 0.95, "max_tokens": 4096,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "chat_template_kwargs": {"enable_thinking": True}, "thinking_token_budget": 2048}
    req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % PORT, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        return (json.load(urllib.request.urlopen(req, timeout=900))["choices"][0]["message"].get("content") or "").strip()
    except Exception as exc:
        return "ERR " + str(exc)[:100]


def both(r):
    return "## Patch 1\n```diff\n%s```\n\n## Patch 2\n```diff\n%s```" % (r["patches"][0], r["patches"][1])


W_SYS = ("You write one short Python script that shows the behaviour a GitHub issue is about. The script is run twice in the "
         "project (the package is importable), once with each of two candidate patches applied, and the two outputs are "
         "compared. Print the values that matter with print(repr(...)). No asserts, no network, no input(), no files "
         "outside the current folder, at most 40 lines. Catch nothing: an exception is a useful output too.")
W_ASK = ("Write the script: it must exercise the code that the two patches change, in the situation the issue describes, so "
         "that the output shows whether the issue is fixed. Reply with only the code in one ```python block.")
if TAG.startswith("b"):       # the first wording (tag a) got self-contained mock-ups of both patches in 30 of 41 scripts
    W_SYS = ("You write one short Python script that calls a real project's code to show the behaviour a GitHub issue is about. "
             "Two copies of the project exist, each with one candidate patch already applied. Your script is run once in each "
             "copy, unchanged, and the two outputs are compared. So the script must IMPORT the project's own modules (for example "
             "`from fastapi import FastAPI`, `from rich.text import Text`, `import requests`) and call them. Never copy, re-implement "
             "or mock the project's functions or the patches in the script, and never mention the patches in it. Print the "
             "values that matter with print(repr(...)). No asserts, no network, no input(), at most 30 lines.")
    W_ASK = ("Write the script: import the project and run the situation the issue describes through the code the patches change, "
             "printing the result. Reply with only the code in one ```python block.")
J_SYS = "You are a careful senior engineer choosing between two candidate patches for the same GitHub issue. Exactly one of them is correct."
J_ASK = "Which patch fixes the issue correctly? Give one sentence per patch, then a last line that is exactly `ANSWER: 1` or `ANSWER: 2`."


def new_file(path, text):
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return "diff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n%s\n" % (
        path, path, path, len(lines), "\n".join("+" + l for l in lines))


def write():
    OUT.mkdir(parents=True, exist_ok=True)

    def one(r):
        text = ask(W_SYS, "## The issue\n%s\n\n%s\n\n%s" % (statements[r["task"]], both(r), W_ASK))
        m = re.search(r"```(?:python)?\n(.*?)```", text, re.S)
        return m.group(1) if m else ""
    with cf.ThreadPoolExecutor(6) as ex:
        scripts = list(ex.map(one, pairs))
    json.dump(scripts, open(OUT / "scripts.json", "w"), indent=1)
    used, batches = collections.defaultdict(int), collections.defaultdict(list)
    for r, s in zip(pairs, scripts):
        if not s.strip():
            continue
        b = used[r["task"]]
        used[r["task"]] += 1
        d = OUT / ("batch%d" % b) / "patches"
        d.mkdir(parents=True, exist_ok=True)
        (d / (r["task"] + ".patch")).write_text(new_file("_pp/script.py", s) + new_file("_pp/patch1.diff", r["patches"][0])
                                                + new_file("_pp/patch2.diff", r["patches"][1]))
        batches[b].append(r["i"])
    json.dump(batches, open(OUT / "batches.json", "w"))
    print("%d pairs, scripts written %d, batches %d" % (len(pairs), sum(1 for s in scripts if s.strip()), len(batches)))


def outputs():
    scripts = json.load(open(OUT / "scripts.json"))
    batches = json.load(open(OUT / "batches.json"))
    res = {}
    for b, idx in batches.items():
        for i in idx:
            f = OUT / ("batch%s" % b) / "out" / (pairs[i]["task"] + ".txt")
            if not f.exists():
                continue
            m = re.search(r"=====OUT1 \(([^)]*)\)\n(.*?)\n=====OUT2 \(([^)]*)\)\n(.*?)\n=====END", f.read_text(), re.S)
            if m:
                res[i] = dict(script=scripts[i], meta1=m.group(1), out1=m.group(2), meta2=m.group(3), out2=m.group(4))
    return res


def judge():
    res = outputs()
    differ = {i: o for i, o in res.items() if o["out1"].strip() != o["out2"].strip() and "apply 0" in o["meta1"] and "apply 0" in o["meta2"]}
    print("%d pairs | script ran for %d | outputs differ between the patches in %d" % (len(pairs), len(res), len(differ)))

    def one(job):
        r, mode = job
        user = "## The issue\n%s\n\n%s\n\n" % (statements[r["task"]], both(r))
        if mode == "outputs":
            o = differ[r["i"]]
            user += ("## A test script\n```python\n%s```\n\n## Its output with patch 1 applied\n```\n%s\n```\n\n## Its output with patch 2 applied\n```\n%s\n```\n\n"
                     % (o["script"], o["out1"][-1500:], o["out2"][-1500:]))
        got = []
        for _ in range(N):
            text = ask(J_SYS, user + J_ASK)
            m = re.findall(r"ANSWER:\s*([12])", text)
            got.append(int(m[-1]) if m else 0)
        return got
    jobs = [(r, mode) for r in pairs for mode in ("plain", "outputs") if mode == "plain" or r["i"] in differ]
    with cf.ThreadPoolExecutor(6) as ex:
        answers = list(ex.map(one, jobs))
    tab = collections.defaultdict(dict)
    for (r, mode), a in zip(jobs, answers):
        tab[r["i"]][mode] = a
    json.dump({"answers": tab, "outputs": res}, open(OUT / "judge.json", "w"), indent=1)
    acc = lambda sel, mode: sum(sum(x == pairs[i]["good"] for x in tab[i][mode]) for i in sel) / max(1, sum(len(tab[i][mode]) for i in sel))
    alli, d, nd = list(tab), [i for i in tab if i in differ], [i for i in tab if i not in differ]
    print("plain judge, all %d pairs: %.0f%% | on the %d pairs whose outputs differ: plain %.0f%%, with outputs %.0f%% | on the other %d: plain %.0f%%" % (
        len(alli), 100 * acc(alli, "plain"), len(d), 100 * acc(d, "plain"), 100 * acc(d, "outputs"), len(nd), 100 * acc(nd, "plain")))
    comb = (sum(sum(x == pairs[i]["good"] for x in tab[i]["outputs"]) for i in d) + sum(sum(x == pairs[i]["good"] for x in tab[i]["plain"]) for i in nd)) / (N * len(alli))
    print("outputs where they differ, plain elsewhere: %.0f%% (live picker on these pairs: %.0f%%)" % (100 * comb, 100 * sum(r["ok_chosen"] for r in pairs) / len(pairs)))
    for i in d:
        r = pairs[i]
        print("  %-26s %-14s good %d | plain %s | with outputs %s" % (r["run"][:26], r["task"], r["good"], tab[i]["plain"], tab[i]["outputs"]))


{"write": write, "judge": judge}[sys.argv[1]]()
