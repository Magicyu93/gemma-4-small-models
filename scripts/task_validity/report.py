"""Compile per-task validity from the verification runs into a CSV + markdown table + task lists."""
import csv
import json
import re
import sys
from pathlib import Path

S = Path(sys.argv[1])            # scratch tv dir
P = Path(sys.argv[2])            # project dir
DEV = P.parent / "gemma-4-developer-agent"
R = S / "runs"


def rows(d: Path) -> dict:
    out = {}
    for f in [d / "task_results.jsonl", *d.glob("*/task_results.jsonl")]:
        if f.exists():
            for line in f.read_text().splitlines():
                if line.strip():
                    r = json.loads(line)
                    r["_dir"] = f.parent
                    out[r["instance_id"]] = r
    return out


def ok(r):
    return None if r is None else bool(r.get("resolved"))


def log_of(r):
    if not r:
        return ""
    p = r["_dir"] / "test_outputs" / f"{r['instance_id']}.log"
    return p.read_text(errors="replace") if p.exists() else (r.get("error") or "")


def cause(text: str) -> str:
    pats = [
        (r"Router\.__init__\(\) got an unexpected keyword argument '(on_startup|on_shutdown)'", "starlette too new (newest wheel always picked)"),
        (r"No module named '([A-Za-z0-9_\.]+)'", "missing module: {0}"),
        (r"fixture 'httpbin'", "pytest_httpbin never installed (harness skip list)"),
        (r"Network is unreachable", "test needs a routed network (connect-timeout tests)"),
        (r"module 'httpx' has no attribute", "installed httpx shadows the snapshot's httpx"),
        (r"parse_authorization_header", "werkzeug too new for pytest-httpbin"),
        (r"Failed to apply test_patch", "test_patch does not apply"),
    ]
    for pat, label in pats:
        m = re.search(pat, text)
        if m:
            return label.format(*m.groups())
    failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", text, re.M)
    e = re.search(r"^E\s+(.+)$", text, re.M)
    bits = []
    if failed:
        bits.append(f"{len(failed)} failing: {failed[0]}")
    if e:
        bits.append(e.group(1).strip()[:110])
    return "; ".join(bits) or (text.strip().splitlines() or ["no output"])[-1][:120]


tasks = [json.loads(l) for l in (P / "competition_data/tasks.jsonl").read_text().splitlines() if l.strip()]
sg1, sg2, se = rows(R / "stock_gold1"), rows(R / "stock_gold2"), rows(R / "stock_empty")
fg1, fg2, fe = rows(R / "fixed_gold1"), rows(R / "fixed_gold2"), rows(R / "fixed_empty")
og, oe = rows(DEV / "results/off_gold"), rows(DEV / "results/off_empty")
cv = {json.loads(l)["instance_id"]: json.loads(l) for l in (DEV / "harness/gold_validation.jsonl").read_text().splitlines() if l.strip()}
v47 = set((P / "task_lists/valid47.txt").read_text().split())

out = []
for t in tasks:
    i = t["instance_id"]
    s_g = [ok(sg1.get(i)), ok(sg2.get(i))]
    f_g = [ok(fg1.get(i)), ok(fg2.get(i))]
    s_e, f_e = ok(se.get(i)), ok(fe.get(i))
    stock_valid = all(x is True for x in s_g) and s_e is False
    fixed_valid = all(x is True for x in f_g) and f_e is False
    flaky = (s_g[0] is not None and s_g[0] != s_g[1]) or (f_g[0] is not None and f_g[0] != f_g[1])
    if stock_valid and fixed_valid:
        verdict = "A: gradeable in stock official sandbox"
    elif fixed_valid:
        verdict = "B: gradeable only with corrected deps"
    elif stock_valid:
        verdict = "A*: stock passes, corrected deps fail"
    elif flaky:
        verdict = "C: flaky"
    elif f_e is True and any(f_g):
        verdict = "C: empty patch also passes"
    else:
        verdict = "C: reference fix fails"
    if stock_valid:
        why_stock = ""
    elif s_e is True and all(s_g):
        why_stock = "empty patch also passes"
    else:
        why_stock = cause(log_of(sg1.get(i) if not s_g[0] else sg2.get(i)))
    if fixed_valid:
        why_fixed = ""
    elif f_e is True and all(f_g):
        why_fixed = "empty patch also passes"
    else:
        why_fixed = cause(log_of(fg1.get(i) if not f_g[0] else fg2.get(i)))
    title = (t["problem_statement"].strip().splitlines() or [""])[0][:90]
    fmt = lambda v: "-" if v is None else ("P" if v else "F")
    out.append({
        "instance_id": i, "repo": t["repo"], "created": t["created_at"][:10], "title": title,
        "verdict": verdict, "in_valid47": i in v47,
        "stock_gold": "".join(fmt(x) for x in s_g), "stock_empty": fmt(s_e),
        "fixed_gold": "".join(fmt(x) for x in f_g), "fixed_empty": fmt(f_e),
        "prev_official_gold": fmt(ok(og.get(i))), "prev_official_empty": fmt(ok(oe.get(i))),
        "custom_harness_valid": cv.get(i, {}).get("valid"),
        "env_image": cv.get(i, {}).get("image", "").split(":")[-1],
        "why_not_stock": why_stock, "why_not_fixed": why_fixed,
    })

# Follow-up experiments (variants/): older render libraries for rich, and root causes for the rest.
PYG = "B2: gradeable with era Pygments"
OVERRIDE = {
    "rich_3064": (PYG, "Pygments 2.15.1: gold P, empty F (2.16+ changes markdown code-block colours)"),
    "rich_3130": (PYG, "Pygments 2.15.1: gold P, empty F"),
    "rich_3296": (PYG, "Pygments 2.18.0: gold P, empty F"),
    "rich_3469": (PYG, "Pygments 2.16.1-2.18.0: gold P, empty F"),
    "rich_3782": (PYG, "Pygments 2.19.1-2.19.2: gold P, empty F"),
    "rich_4070": (PYG, "Pygments 2.19.1-2.19.2: gold P, empty F"),
    "rich_4079": (PYG, "Pygments 2.19.1-2.20.0: gold P, empty F"),
    "rich_3472": ("C: not gradeable (Python 3.13)", "existing test_attrs_broken_310 expects the pre-3.13 AttributeError text; no dependency fixes it"),
    "rich_3486": ("C: not gradeable (Python 3.13)", "required test is skipif(Python >= 3.11), so it can never pass in the 3.13 sandbox"),
    "fastapi_14186": ("C: not gradeable (required test skipped)", "required test test_model_description_escaped_with_formfeed is skipped in the sandbox (pydantic v1 test)"),
    "fastapi_15745": ("C: not gradeable (harness -p no:anyio)", "3 async tests need the anyio pytest plugin; the harness always runs pytest -p no:anyio"),
    "fastapi_15763": ("C: not gradeable (harness -p no:anyio)", "same 3 async tests; harness runs pytest -p no:anyio"),
    "fastapi_15785": ("C: not gradeable (harness -p no:anyio)", "same 3 async tests; harness runs pytest -p no:anyio"),
    "fastapi_14077": ("C: empty patch also passes", "with correct deps the hidden tests pass without any fix"),
    "fastapi_14873": ("C: empty patch also passes", "hidden tests pass without any fix in both environments"),
    "fastapi_14851": ("A*: stock only (empty passes with correct deps)", "fails empty only because stock starlette 1.6.0 breaks it; with correct deps the empty patch passes"),
}
NET = "4 connect-timeout tests need a routed network; the harness runs containers with network_mode=none"
for t, extra in {"requests_6589": NET + "; plus test_redirecting_to_bad_url (DID NOT RAISE InvalidURL)",
                 "requests_6592": NET + " (also needs werkzeug<3 for its httpbin; with werkzeug 2.3.8 only the 4 timeouts fail)",
                 "requests_6629": NET + "; plus test_redirecting_to_bad_url",
                 "requests_6757": NET + "; plus 2 TLS tests whose bundled test certificates have expired",
                 "requests_7328": NET, "requests_7433": NET, "requests_7502": NET, "requests_7505": NET}.items():
    OVERRIDE[t] = ("C: not gradeable (offline sandbox)", extra)
for r in out:
    if r["instance_id"] in OVERRIDE:
        r["verdict"], r["note"] = OVERRIDE[r["instance_id"]]
    else:
        r["note"] = ""

order = {"A": 0, "A*": 1, "B": 2, "B2": 3, "C": 4}
out.sort(key=lambda r: (order[r["verdict"].split(":")[0]], r["repo"], r["instance_id"]))
with open(P / "task_lists/task_validity.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
for old in ("verified_stock.txt", "verified_fixed_deps.txt"):
    (P / "task_lists" / old).unlink(missing_ok=True)
for name, pred in [("gradeable_correct_deps.txt", lambda r: r["verdict"].startswith(("A:", "B:", "B2:"))),
                   ("not_gradeable.txt", lambda r: r["verdict"].startswith("C"))]:
    (P / "task_lists" / name).write_text("".join(r["instance_id"] + "\n" for r in out if pred(r)))
json.dump(out, open(S / "report.json", "w"), indent=1)

from collections import Counter
c = Counter((r["verdict"], r["repo"]) for r in out)
for k, v in sorted(c.items()):
    print(f"{v:4d}  {k[0]:45s} {k[1]}")
print("gradeable with correct deps:", sum(r["verdict"].startswith(("A:", "B:", "B2:")) for r in out))
print("valid47 reproduced by stock:", {r["instance_id"] for r in out if r["verdict"].startswith("A")} == v47)

# markdown table for docs/
lines = ["| task | repo | created | verdict | stock gold×2 / empty | correct-deps gold×2 / empty | why / note |", "|---|---|---|---|---|---|---|"]
for r in out:
    why = r["note"] or r["why_not_stock"] or ""
    why = why.replace("|", "\\|").replace("\n", " ")[:160]
    lines.append(f"| `{r['instance_id']}` | {r['repo'].split('/')[1]} | {r['created']} | {r['verdict']} | "
                 f"{r['stock_gold']} / {r['stock_empty']} | {r['fixed_gold']} / {r['fixed_empty']} | {why} |")
(S / "table.md").write_text("\n".join(lines) + "\n")
