"""Rank the source files of /workspace for a few names from the issue (v11 locate skill, renamed find on 2026-11-19).

Run through run_skill_script (one tool call) with the names as positional_args. Any argument form works:
positional_args, an args list or an args object; every token that looks like a name is used.
Prints the 5 best files (BM25 over identifier words + a bonus for def/class of an exact name) and, for each,
the line numbers of the matching definitions and uses, so read_file can be given an exact range.
Files under docs_src/, docs/, examples/ and scripts/ score x0.3 (fastapi's many tiny tutorials crowded out the
package). Offline check on the 129 tasks (names = code identifiers of the issue, at most 8): the upstream
fix's file is ranked 1st in 58/128 tasks, in the top 3 in 82/128, in the top 5 in 90/128.
Self-contained (skill scripts run as standalone files). Never writes anything.
"""
import collections
import math
import os
import re
import sys

WS = "/workspace"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "build", "dist", ".tox", "site-packages"}
JUNK = {"verify", "locate", "scripts/find.py", "find.py", "scripts", "skill_name", "file_path", "args",
        "positional_args", "names", "name", "query", "keywords"}
STOP = set("the a an and or of to in is it be for on with as by this that not are was from at if when use using "
           "should can we i you but have has do does get set new add fix bug issue error self none true false "
           "return import def class python file code value values which will would there their into also than "
           "then just like only more some any all one two may make makes".split())


def is_test(p):
    return bool(re.search(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|conftest\.py$", p))


def split_ident(w):
    out = [w.lower()]
    for part in re.split(r"_+", w):
        out += [x.lower() for x in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", part)]
    return out


def toks(text):
    r = []
    for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", text):
        for x in split_ident(w):
            if len(x) > 2 and x not in STOP:
                r.append(x)
    return r


def names_from_argv(argv):
    names = []
    for a in argv:
        if a == "--" or (a.startswith("--") and re.match(r"^--[A-Za-z_]+$", a)) or a in JUNK:
            continue
        for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", a):
            if len(w) > 2 and w.lower() not in STOP and w not in JUNK and w not in names:
                names.append(w)
    return names[:12]


def source_files():
    out = {}
    for root, dirs, files in os.walk(WS):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            # hidden files: the skill executor writes its own .adk_exec_<id>.py into /workspace while this runs,
            # and it contains the search names, so it ranked 1st (v12 sanity run, fastapi_11355)
            if not f.endswith(".py") or f.startswith("."):
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, WS)
            if is_test(rel):
                continue
            try:
                if os.path.getsize(full) > 400000:
                    continue
                out[rel] = open(full, encoding="utf8", errors="replace").read()
            except OSError:
                pass
    return out


def main():
    names = names_from_argv(sys.argv[1:])
    if not names:
        print("No names given. Run `python3 /tmp/find.py` followed by 2-8 names from the issue separated by spaces "
              "(functions, classes, parameters, options).")
        return
    fs = source_files()
    if not fs:
        print("No Python source files found under /workspace.")
        return
    q = collections.Counter(t for n in names for t in split_ident(n) if len(t) > 2 and t not in STOP)
    docs = {p: collections.Counter(toks(c) + toks(p.replace("/", " ").replace(".py", "")) * 3) for p, c in fs.items()}
    n_docs = len(docs)
    avg = sum(sum(d.values()) for d in docs.values()) / n_docs
    df = collections.Counter(t for d in docs.values() for t in d)
    defs = {n: re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+%s\b" % re.escape(n), re.M) for n in names}
    uses = {n: re.compile(r"\b%s\b" % re.escape(n)) for n in names}
    score = {}
    for p, d in docs.items():
        length = sum(d.values())
        s = 0.0
        for t, qf in q.items():
            if t in d:
                idf = math.log(1 + (n_docs - df[t] + .5) / (df[t] + .5))
                tf = d[t]
                s += idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * length / avg)) * min(qf, 3)
        c = fs[p]
        for n in names:
            if defs[n].search(c):
                s += 8
            elif uses[n].search(c):
                s += 1.5
        if p.startswith(("docs_src/", "docs/", "examples/", "scripts/")):
            s *= 0.3
        score[p] = s
    best = [p for p in sorted(score, key=lambda p: -score[p]) if score[p] > 0][:5]
    print("names: " + ", ".join(names))
    if not best:
        print("No file matches these names. Try other names from the issue, or git grep -n.")
        return
    print("Best files for these names (most likely first), with line numbers:")
    for p in best:
        lines = fs[p].splitlines()
        hits_def, hits_use = [], []
        for i, line in enumerate(lines, 1):
            for n in names:
                if defs[n].match(line):
                    hits_def.append((i, line.strip()))
                    break
                if uses[n].search(line):
                    hits_use.append((i, line.strip()))
                    break
        print("%s (%d lines)" % (p, len(lines)))
        for i, line in (hits_def[:4] + hits_use[:max(0, 4 - len(hits_def[:4]))]):
            print("  line %d: %s" % (i, line[:110]))
    print("NEXT: print the most relevant hits in one call: `python3 /tmp/show.py` followed by ranges FILE:START-END, "
          "each from about 20 lines before to 30 lines after a line number shown.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never crash: always give the model a usable answer
        print("find.py failed (%s: %s); use git grep -n instead." % (type(exc).__name__, str(exc)[:160]))
