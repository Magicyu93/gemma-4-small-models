"""Static comparison of each agent-written test with the task's hidden test (test_patch). -> mimic.json"""
import json, re, keyword, builtins, collections, csv, os, glob
from common import *
D = json.load(open("data.json"))
STOP = set(keyword.kwlist) | set(dir(builtins)) | {"self", "cls", "pytest", "__name__", "__main__", "main", "e", "f", "i", "x", "sys", "os", "re"}
ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
def strip_strings(code):
    return re.sub(r"(\"\"\".*?\"\"\"|'''.*?'''|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')", " S ", code, flags=re.S)
def ids(code):
    c = re.sub(r"#[^\n]*", "", strip_strings(code))
    return {w for w in ID.findall(c) if w not in STOP and len(w) > 1 and w != "S"}
def calls(code):
    c = re.sub(r"#[^\n]*", "", strip_strings(code))
    return {m.group(1) for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", c) if m.group(1) not in STOP and len(m.group(1)) > 1}
def strs(code):
    out = set()
    for m in re.finditer(r"\"((?:\\.|[^\"\\\n]){4,80})\"|'((?:\\.|[^'\\\n]){4,80})'", code):
        out.add((m.group(1) or m.group(2)).strip().lower())
    return out
def added(patch, tests_only=None):
    out = []; cur = None
    for l in patch.splitlines():
        if l.startswith("+++ "):
            cur = l[6:] if l.startswith("+++ b/") else None
        elif l.startswith("+") and not l.startswith("+++") and cur and cur.endswith(".py"):
            out.append(l[1:])
    return "\n".join(out)
def changed(patch):
    return "\n".join(l[1:] for l in patch.splitlines() if (l.startswith("+") or l.startswith("-")) and not l.startswith(("+++", "---")))
def hidden_fail(t):
    f = P + "/results/baseline/fixed_empty/test_outputs/%s.log" % t
    if not os.path.isfile(f): return "nolog"
    txt = open(f, errors="replace").read()
    kinds = collections.Counter()
    for m in re.finditer(r"(?m)^E +((?:[A-Za-z_]+\.)*([A-Za-z_]+(?:Error|Exception|Warning))|assert\b|Failed)", txt):
        k = m.group(2) or m.group(1)
        kinds[k] += 1
    if not kinds:
        return "passes" if re.search(r"\d+ passed", txt) and not re.search(r"\d+ (failed|error)", txt) else "other"
    k = kinds.most_common(1)[0][0]
    if k in ("AssertionError", "assert", "Failed"): return "assert"
    if k in ("ImportError", "ModuleNotFoundError", "AttributeError", "NameError"): return "missing-name"
    if k == "TypeError": return "type-error"
    return "raises:" + k
def style(code):
    s = {}
    s["pytest_fn"] = len(re.findall(r"(?m)^(?:async )?def test_\w+", code))
    s["asserts"] = len(re.findall(r"(?m)^\s*assert\b", code))
    s["raises"] = "pytest.raises" in code or "assertRaises" in code
    s["swallow"] = bool(re.search(r"except (?:Exception|BaseException)?[^\n]*:\s*\n\s*(?:print|pass|traceback)", code)) or bool(re.search(r"except:\s*\n", code))
    s["exit1"] = bool(re.search(r"sys\.exit\(\s*1|raise SystemExit\(\s*1|exit\(1\)", code))
    s["mock"] = bool(re.search(r"\bmock\b|MagicMock|monkeypatch|@patch|patch\(", code))
    s["defines_stub"] = bool(re.search(r"(?m)^class (Mock|Fake|Dummy|Stub)\w*", code))
    s["lines"] = code.count("\n")
    s["testclient"] = "TestClient" in code
    return s
nature = {r["task"]: r for r in csv.DictReader(open(P + "/task_lists/task_nature.csv"))}
H = {}
for t, task in TASKS.items():
    tp = task["test_patch"]; ha = added(tp)
    gold = changed(task["patch"])
    files = re.findall(r"(?m)^\+\+\+ b/(\S+)", tp)
    newf = len(re.findall(r"(?m)^@@ -0,0 ", tp))
    H[t] = {"ids": ids(ha), "calls": calls(ha), "strs": strs(ha), "gold_ids": ids(gold), "fail": hidden_fail(t), "style": style(ha),
            "files": files, "new_files": newf, "lines": ha.count("\n") + 1, "repo": task["repo"] if "repo" in task else t.rsplit("_", 1)[0]}
AUTH = {"v12s2": "test_writer", "v13": "explorer", "v14": "planner", "v15": "planner", "v15r2": "planner"}
out = {}
for run, rows in D.items():
    o = {}
    for t, r in rows.items():
        w = [x for x in r["writes"] if x[1] == AUTH[run]] or r["writes"]
        if not w: continue
        code = w[-1][3]; h = H[t]
        a_ids, a_calls, a_strs = ids(code), calls(code), strs(code)
        link = h["ids"] & h["gold_ids"]             # names the hidden test shares with the fix
        o[t] = {"style": style(code),
                "call_recall": len(h["calls"] & a_calls) / len(h["calls"]) if h["calls"] else None,
                "id_jacc": len(h["ids"] & a_ids) / len(h["ids"] | a_ids) if (h["ids"] | a_ids) else None,
                "id_recall": len(h["ids"] & a_ids) / len(h["ids"]) if h["ids"] else None,
                "str_recall": len(h["strs"] & a_strs) / len(h["strs"]) if h["strs"] else None,
                "n_link": len(link), "link_recall": len(link & a_ids) / len(link) if link else None,
                "gold_ids_hit": len(h["gold_ids"] & a_ids), "code": code}
    out[run] = o
json.dump({"H": {t: {k: (sorted(v) if isinstance(v, set) else v) for k, v in h.items()} for t, h in H.items()}, "A": out,
           "nature": nature}, open("mimic.json", "w"))
import statistics as st
print("hidden tests: fail kind on original code:", collections.Counter(h["fail"] for h in H.values()).most_common())
print("hidden: median added lines %d; share with string literals %d/129; names shared with the fix: median %d, zero in %d" % (
    st.median([h["lines"] for h in H.values()]), sum(bool(h["strs"]) for h in H.values()),
    st.median([len(h["ids"] & h["gold_ids"]) for h in H.values()]), sum(not (h["ids"] & h["gold_ids"]) for h in H.values())))
for run, o in out.items():
    def med(k):
        v = [x[k] for x in o.values() if x[k] is not None]
        return "%.2f (n=%d)" % (st.median(v), len(v)) if v else "-"
    S = lambda k: sum(bool(x["style"][k]) for x in o.values())
    print("== %s n=%d | call recall %s | id recall %s | id jaccard %s | string recall %s | fix-linked name recall %s" % (
        run, len(o), med("call_recall"), med("id_recall"), med("id_jacc"), med("str_recall"), med("link_recall")))
    print("   style: pytest test fn %d, has assert %d, raises %d, swallows exceptions %d, mock %d, stub classes %d, TestClient %d, median lines %d" % (
        S("pytest_fn"), S("asserts"), S("raises"), S("swallow"), S("mock"), S("defines_stub"), S("testclient"), st.median([x["style"]["lines"] for x in o.values()])))
