"""v24 (two attempts in /workspace/w1 and /workspace/w2, then pick/choose: see the end of this file). Based on the
v16 agent-computer interface: one file, installed by setup.py as shell commands in /usr/local/bin.

Commands (argv[1] picks one): search, view, edit, insert, undo, tests, review, repro (v19: the issue's own example).
A3 adds a time/stage line after every command and a notice for repeated view/search calls.
Design (docs/v16_plan.md, guide principle 3): bounded output, line numbers everywhere, edits by line range with a
syntax check that undoes a broken edit, warnings for the usual off-by-one slips. Never crashes: every failure
prints a usable message. Writes only the file being edited and its backups under /tmp/swe.
"""
import ast
import collections
import hashlib
import io
import json
import math
import os
import re
import shutil
import sys
import time

def sandbox_paths():
    """(workspace, tmp, bin, lib) of this task's sandbox. With the Docker sandbox: /workspace, /tmp, /usr/local/bin,
    /usr/local/lib/swe. Without a Docker daemon (the harness's subprocess sandbox, e.g. in a Kaggle notebook) each task
    has a folder with workspace/, tmp/ and venv/; the harness sets TMPDIR to its tmp/ and rewrites /workspace, /tmp and
    /usr/local/bin in shell command lines only, not inside a script, so the script has to find the folder itself."""
    tmp = os.path.realpath(os.environ.get("TMPDIR") or "/tmp")
    root = os.path.dirname(tmp)
    if os.path.basename(tmp) == "tmp" and root != "/" and os.path.isdir(os.path.join(root, "workspace")):
        vbin = os.path.join(root, "venv", "bin")
        return (os.path.join(root, "workspace"), tmp, vbin if os.path.isdir(vbin) else "/usr/local/bin",
                os.path.join(root, "swe_lib"))
    return "/workspace", "/tmp", "/usr/local/bin", "/usr/local/lib/swe"


ROOT, TMP = sandbox_paths()[:2]
TREES = ('w1', 'w2')        # each attempt has its own copy of the repository: /workspace/w1, /workspace/w2, ...
SHARED = TMP + "/swe"         # the session clock, the suite result and the picker's files


def _tree():
    t = os.environ.get("SWE_TREE", "")
    if t in TREES:
        return t
    try:
        cwd = os.getcwd()
    except OSError:
        return ""
    for t in TREES:
        if cwd == ROOT + "/" + t or cwd.startswith(ROOT + "/" + t + "/"):
            return t
    return ""


TREE = _tree()              # "" outside the copies (the picker, or a submission without copies)
WS = ROOT + "/" + TREE if TREE else ROOT
STATE = TMP + "/swe_" + TREE if TREE else SHARED
PFX = TREE + "/" if TREE else ""
TWIN_SECS = 270             # an attempt's time; the rest of the session is the picker's
SESSION = 360               # the session limit in seconds (eval_config.yaml)
TWIN_STOP = 15              # commands stop this many seconds before that
TWIN_CALLS = 40             # helper commands per attempt (the session has 100 tool calls for all of them and the picker)
BUDGET = TWIN_SECS if TREE else SESSION
BUDGET_LABEL = "4m30s" if TREE else "%dm" % (SESSION // 60)
RAW0, RAW1 = ("\x01", "\x02") if TREE else ("", "")     # around file text that must reach the agent unchanged
DONE_TEXT = "reply with the single word DONE"
SELF_SUBMIT = False         # the attempts have submit_patch themselves: helper lines keep saying "call submit_patch"
# An attempt whose time or calls are over is told that its work is complete, not that something is forbidden: replayed
# on 19 real decisions after a refusal, "the commands are switched off ... reply DONE" got DONE in 16%, this wording 42%
# (a refused agent that keeps calling burns the session's tool calls: v24d full run, rich_4075, 45 refused calls).
COMPLETE = ("Your work on this task is complete and has been handed in. Nothing more can be changed. Reply with the "
            "single word DONE.")
TIME_UP = CALLS_UP = OTHER_DONE = COMPLETE
GRACE = 90                  # seconds an attempt may go on after another one finished cleanly; 0 = off
NO_TREE = ("This command only works inside your own copy of the repository. Send the same command again with "
           "`cd ` and your folder (it is named in your instructions and in your setup output) and ` && ` in front.")
MAX_VIEW = 50          # lines per view
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "build", "dist", ".tox", "site-packages"}
STOP = set("the a an and or of to in is it be for on with as by this that not are was from at if when use using "
           "should can we i you but have has do does get set new add fix bug issue error self none true false "
           "return import def class python file code value values which will would there their into also than "
           "then just like only more some any all one two may make makes".split())


# ----------------------------------------------------------------------------------------------- helpers
def rel(path):
    p = path.strip()
    for lead in [ROOT + "/" + t + "/" for t in TREES] + [ROOT + "/"]:
        if p.startswith(lead):
            p = p[len(lead):]
            break
    while p.startswith("./"):
        p = p[2:]
    for t in TREES:                        # v24: paths are shown with the attempt's folder in front
        if p.startswith(t + "/"):
            p = p[len(t) + 1:]
    return p


def is_test(p):
    return bool(re.search(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|conftest\.py$", p))


def is_protected(p):
    """Paths the grader strips from the patch (tests, test config, packaging config)."""
    base = os.path.basename(p)
    return is_test(p) or base in {"pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", "setup.py", "noxfile.py"}


def read_lines(path):
    with open(os.path.join(WS, path), encoding="utf8", errors="replace") as f:
        return f.read().split("\n")


def write_text(path, text):
    with open(os.path.join(WS, path), "w", encoding="utf8") as f:
        f.write(text)


def numbered(lines, start):
    return "\n".join("%6d\t%s" % (start + i, l) for i, l in enumerate(lines))


def defs_of(path, text=None):
    """[(start, end, 'def name' / 'class name', depth)] for a Python file, empty when it does not parse."""
    try:
        tree = ast.parse(text if text is not None else "\n".join(read_lines(path)))
    except (SyntaxError, ValueError):
        return []
    out = []

    def walk(node, depth, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kind = "class" if isinstance(ch, ast.ClassDef) else "def"
                start = min([ch.lineno] + [d.lineno for d in ch.decorator_list])
                name = prefix + ch.name
                out.append((start, ch.end_lineno, "%s %s" % (kind, name), depth))
                walk(ch, depth + 1, name + ".")
    walk(tree, 0, "")
    return out


def enclosing(defs, line):
    best = None
    for s, e, label, d in defs:
        if s <= line <= e and (best is None or d > best[3]):
            best = (s, e, label, d)
    return best


def resolve(path):
    p = rel(path)
    full = os.path.join(WS, p)
    if os.path.isfile(full):
        return p, None
    base = os.path.basename(p)
    hits = []
    for root, dirs, files in os.walk(WS):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        if base in files:
            hits.append(os.path.relpath(os.path.join(root, base), WS))
    if len(hits) == 1:
        return hits[0], "(no %s; using %s)" % (p, hits[0])
    if hits:
        return None, "No file %s. Files with that name: %s" % (p, ", ".join(sorted(hits)[:6]))
    return None, "No file %s under /workspace." % p


def to_int(s, what):
    try:
        return int(str(s).strip().rstrip(",:"))
    except ValueError:
        raise SystemExit("%s must be a line number, got %r." % (what, s))


# ----------------------------------------------------------------------------------------------- search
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


def source_files(tests=False):
    out = {}
    for root, dirs, files in os.walk(WS):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            if not f.endswith(".py") or f.startswith(".adk_exec"):
                continue
            full = os.path.join(root, f)
            r = os.path.relpath(full, WS)
            if is_test(r) != tests:
                continue
            try:
                if os.path.getsize(full) > 400000:
                    continue
                out[r] = open(full, encoding="utf8", errors="replace").read()
            except OSError:
                pass
    return out


def cmd_search(args):
    """search WORD [WORD ...] [--tests]: rank source files (BM25 + def/class bonus, v11 find.py: gold file top-3
    in 82/128 tasks) and show the matching lines with their enclosing function and its line range. A quoted
    phrase (with spaces or punctuation) is also searched literally."""
    want_tests = "--tests" in args
    args = [a for a in args if a != "--tests"]
    phrases = [a for a in args if re.search(r"[^A-Za-z0-9_]", a.strip()) and len(a.strip()) >= 4]
    names = []
    for a in args:
        for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", a):
            if len(w) > 2 and w.lower() not in STOP and w not in names:
                names.append(w)
    names = names[:12]
    if not names and not phrases:
        print("Give 2-8 words from the issue: function, class, parameter or option names, or a quoted error message.")
        return
    fs = source_files(tests=want_tests)
    if not fs:
        print("No %s Python files under /workspace." % ("test" if want_tests else "source"))
        return
    q = collections.Counter(t for n in names for t in split_ident(n) if len(t) > 2 and t not in STOP)
    docs = {p: collections.Counter(toks(c) + toks(p.replace("/", " ").replace(".py", "")) * 3) for p, c in fs.items()}
    n_docs = len(docs)
    avg = sum(sum(d.values()) for d in docs.values()) / n_docs or 1
    df = collections.Counter(t for d in docs.values() for t in d)
    defs_re = {n: re.compile(r"^\s*(?:async\s+)?(?:def|class)\s+%s\b" % re.escape(n), re.M) for n in names}
    uses_re = {n: re.compile(r"\b%s\b" % re.escape(n)) for n in names}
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
            if defs_re[n].search(c):
                s += 8
            elif uses_re[n].search(c):
                s += 1.5
        for ph in phrases:
            if ph.strip() in c:
                s += 10
        if p.startswith(("docs_src/", "docs/", "examples/", "scripts/", "benchmarks/")):
            s *= 0.3
        score[p] = s
    ranked = [p for p in sorted(score, key=lambda p: -score[p]) if score[p] > 0]
    best = ranked[:5]
    if not best:
        print("No file matches %s. Try other words from the issue." % ", ".join(names + phrases))
        return
    print("Best %s files for: %s" % ("test" if want_tests else "source", ", ".join(names + ['"%s"' % p for p in phrases])))
    for p in best:
        lines = fs[p].split("\n")
        dd = defs_of(p, fs[p])
        hits = []
        for i, line in enumerate(lines, 1):
            kind = None
            if any(ph.strip() in line for ph in phrases):
                kind = 0
            elif any(defs_re[n].match(line) for n in names):
                kind = 1
            elif any(uses_re[n].search(line) for n in names):
                kind = 2
            if kind is not None:
                hits.append((kind, i, line.strip()))
        hits.sort()
        print("\n%s (%d lines)" % (p, len(lines)))
        for kind, i, line in sorted(hits[:5], key=lambda h: h[1]):
            enc = enclosing(dd, i)
            where = "  in %s, lines %d-%d" % (enc[2], enc[0], enc[1]) if enc else ""
            print("  %d: %s%s" % (i, line[:100], where))
        if len(hits) > 5:
            # v24p, the in-file side of SWE-agent's search_file (every match, here grouped by function): the function to
            # change holds a matching line in 80% of the cases, but is among the five lines shown in only 60%
            shown_funcs = set(e[:2] for e in (enclosing(dd, i) for kind, i, line in hits[:5]) if e)
            rest, label = collections.Counter(), {}
            for kind, i, line in hits[5:]:
                e = enclosing(dd, i)
                if e and e[:2] not in shown_funcs:
                    rest[e[:2]] += 1
                    label[e[:2]] = e[2]
            if rest:
                top = sorted(sorted(rest.items(), key=lambda kv: (-kv[1], kv[0]))[:8])
                print("  more matches in: " + "; ".join("%s, lines %d-%d (%d)" % (label[k], k[0], k[1], n) for k, n in top))
            else:
                print("  ... %d more matching lines" % (len(hits) - 5))
    # v24n, after SWE-agent's search_dir (every matching file with its match count, not only the best few): the files
    # ranked 6-20 as one line, the definition of a query name when its file is not among the five shown, and the names
    # that occur nowhere. The agents' real first queries: a gold file is in the top 5 for 74%, in the top 20 for 87%.
    more = ranked[5:20]
    if more:
        def n_hits(p):
            return sum(1 for line in fs[p].split("\n")
                       if any(uses_re[n].search(line) for n in names) or any(ph.strip() in line for ph in phrases))
        counted = [(p, n_hits(p)) for p in more]
        counted = [(p, k) for p, k in counted if k > 0]
        if counted:
            print("\nOther files that match (number of matching lines): " + ", ".join("%s (%d)" % pk for pk in counted))
    elsewhere = []
    for n in names:
        for p, c in fs.items():
            if p in best:
                continue
            m = defs_re[n].search(c)
            if m:
                elsewhere.append("%s in %s:%d" % (n, p, c.count("\n", 0, m.end()) + 1))
    if elsewhere:
        print("Defined in other files: " + "; ".join(elsewhere[:6]) + (" ..." if len(elsewhere) > 6 else ""))
    missing = [n for n in names if not any(uses_re[n].search(c) for c in fs.values())]
    if missing and len(missing) < len(names):
        print("Not found in any %s file: %s." % ("test" if want_tests else "source", ", ".join(missing[:6])))
    print("\nNext: view the most relevant function by its line range.")


LINE_NOTE = ""      # set by view when it offers setlines (v24k)
VIEW_NOTE = ""      # set by view when it shows lines the agent itself changed (v19c)

# ----------------------------------------------------------------------------------------------- view
def viewed_before(path, start, end):
    """This attempt has viewed some of these lines before and the file has not changed since: its edit_file calls on
    them probably failed."""
    try:
        changed = os.path.getmtime(os.path.join(WS, path))
        now = time.time()
        for line in open(CALLS):
            try:
                t, c, a = json.loads(line)
                if c != "view" or len(a) < 3 or now - t < 10 or t < changed or rel(a[0]) != path:
                    continue
                if int(a[1]) <= end and int(a[2]) >= start:
                    return True
            except (ValueError, TypeError):
                continue
    except OSError:
        pass
    return False


def cmd_view(args):
    """view FILE [START [END]]: raw lines under a range header (at most 100). A long file without a range gives its outline."""
    if not args:
        print("Usage: view FILE START END (line numbers), or view FILE for a short file or a long file's outline.")
        return
    # accept FILE 11-27, FILE 11:27, FILE:11-27 and FILE 11,27 besides FILE 11 27
    m = re.match(r"^(.+?):(\d+)(?:[-:,](\d+))?$", args[0])
    if m and not os.path.exists(os.path.join(WS, rel(args[0]))):
        args = [m.group(1), m.group(2)] + ([m.group(3)] if m.group(3) else []) + args[1:]
    if len(args) >= 2:
        m = re.match(r"^(\d+)[-:,](\d+)$", args[1])
        if m:
            args = [args[0], m.group(1), m.group(2)] + args[2:]
    path, note = resolve(args[0])
    if path is None:
        print(note)
        return
    if note:
        print(note)
    lines = read_lines(path)
    if lines and lines[-1] == "":
        lines = lines[:-1]
    n = len(lines)
    if len(args) == 1 and n > MAX_VIEW:
        dd = defs_of(path)
        print("%s has %d lines; outline (line ranges):" % (path, n))
        if not dd:
            print("  (no functions or classes found)")
        shown = 0
        for s, e, label, d in dd:
            if d <= 1:
                print("  %s%d-%d %s" % ("    " * d, s, e, label))
                shown += 1
                if shown >= 60:
                    print("  ... more")
                    break
        print("View a range with: view %s START END" % path)
        return
    start = to_int(args[1], "START") if len(args) > 1 else 1
    end = to_int(args[2], "END") if len(args) > 2 else min(n, start + MAX_VIEW - 1)
    start = max(1, start)
    end = min(n, end)
    if start > n:
        print("%s has only %d lines." % (path, n))
        return
    if end < start:
        print("END must be >= START.")
        return
    cut = end - start + 1 > MAX_VIEW
    if cut:
        end = start + MAX_VIEW - 1
    if TREE and end - start < 60 and not is_protected(path) and viewed_before(path, start, end):
        global LINE_NOTE
        print("%s lines %d-%d of %d, each with its line number on the left (the numbers are not part of the file):" % (path, start, end, n))
        print(RAW0 + "\n".join("%4d| %s" % (start + i, l) for i, l in enumerate(lines[start - 1:end])) + RAW1)
        LINE_NOTE = ("if edit_file does not apply here, replace whole lines by their numbers instead: run_command with command "
                     "setlines %s FIRST LAST <<'EOF', then the new lines with their indentation, then EOF" % path)
    else:
        print("%s lines %d-%d of %d (exact file text below, no line numbers):" % (path, start, end, n))
        print(RAW0 + "\n".join(lines[start - 1:end]) + RAW1)
    try:                                   # v19c: lines of this view that the agent's own landed edit changed
        code, d0 = sh(["git", "diff", "-U0", "--no-color", "HEAD", "--", path])
        hunks = []
        for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", d0, re.M):
            a = int(m.group(1))
            b = a + max(int(m.group(2) if m.group(2) is not None else 1), 1) - 1
            if a <= end and b >= start:
                hunks.append((a, b))
        if hunks and not is_protected(path):
            global VIEW_NOTE
            VIEW_NOTE = 'lines %d-%d above are your own change, already applied: to change them again, copy old_string from this output, not from the text before your change' % (hunks[0][0], hunks[-1][1])
    except Exception:
        pass
    if cut:
        print("(cut at %d lines; view %s %d %d for more)" % (MAX_VIEW, path, end + 1, min(n, end + MAX_VIEW)))


# ----------------------------------------------------------------------------------------------- edit
def backup(path):
    os.makedirs(STATE, exist_ok=True)
    stack = os.path.join(STATE, "undo_" + path.replace("/", "__"))
    os.makedirs(stack, exist_ok=True)
    k = len(os.listdir(stack))
    shutil.copyfile(os.path.join(WS, path), os.path.join(stack, "%04d" % k))
    log("edit %s" % path)


def log(msg):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "log"), "a") as f:
            f.write("%d %s\n" % (time.time(), msg))
    except OSError:
        pass


def read_stdin():
    if sys.stdin is None or sys.stdin.isatty():
        return None
    data = sys.stdin.read()
    if data.endswith("\n"):
        data = data[:-1]
    return data


def text_from_args(rest):
    """New text given as arguments instead of a heredoc (the model often writes edit FILE A B "line1\\nline2"):
    join them and turn the escapes \\n and \\t into real newlines and tabs."""
    rest = [a for a in rest if a != "--delete"]
    if not rest:
        return None
    t = " ".join(rest)
    if "\\n" in t and "\n" not in t:
        t = t.replace("\\n", "\n").replace("\\t", "\t")
    return t


def apply_lines(path, old, start, end, new_lines, what):
    """Replace old[start-1:end] (end = start-1 for a pure insert) by new_lines; check syntax; report."""
    out = old[:start - 1] + new_lines + old[end:]
    text = "\n".join(out)
    if path.endswith(".py"):
        try:
            ast.parse(text)
        except SyntaxError as e:
            ln = e.lineno or start
            lo, hi = max(1, ln - 4), min(len(out), ln + 3)
            print("EDIT UNDONE: the file would not parse: %s at line %s. The file is unchanged." % (e.msg, ln))
            print("This is how it would have looked:")
            print(RAW0 + numbered(out[lo - 1:hi], lo) + RAW1)
            print("Fix the replacement text (indentation, brackets, quotes) and run the edit again.")
            return
    backup(path)
    write_text(path, text)
    delta = len(new_lines) - (end - start + 1)
    print("%s %s: %s." % (what, path, "lines %d-%d replaced by %d lines" % (start, end, len(new_lines))
                         if end >= start else "%d lines inserted before line %d" % (len(new_lines), start)))
    if delta and end < len(old):
        print("Lines after the edit moved by %+d: old line %d is now line %d." % (delta, end + 1, end + 1 + delta))
    warn = []
    nl = [l for l in new_lines if l.strip()]
    if nl and end >= start:
        old_first = old[start - 1] if start - 1 < len(old) else ""
        if old_first.strip() and (len(nl[0]) - len(nl[0].lstrip())) != (len(old_first) - len(old_first.lstrip())):
            warn.append("the first new line is indented differently from the line it replaced")
    if nl:
        before = old[start - 2] if start >= 2 else None
        after = old[end] if end < len(old) else None
        if before is not None and before.strip() and nl[0].strip() == before.strip():
            warn.append("your first new line repeats line %d just above the edit (duplicated?)" % (start - 1))
        if after is not None and after.strip() and nl[-1].strip() == after.strip():
            warn.append("your last new line repeats the line just below the edit (duplicated?)")
    if is_protected(path):
        warn.append("%s is a test or config file: the grader drops it from your patch" % path)
    for w in warn:
        print("WARNING: " + w + ".")
    lo = max(1, start - 3)
    hi = min(len(out), start + len(new_lines) + 2)
    print(RAW0 + numbered(out[lo - 1:hi], lo) + RAW1)


def cmd_edit(args):
    """edit FILE START END, new text from a heredoc: replaces lines START-END (inclusive).
    edit FILE START END --delete removes them."""
    if len(args) < 3:
        print("Usage: edit FILE START END with the new lines in a heredoc (<<'EOF' ... EOF); "
              "edit FILE START END --delete removes lines; insert FILE LINE adds lines before LINE.")
        return
    path, note = resolve(args[0])
    if path is None:
        print(note)
        return
    if note:
        print(note)
    start, end = to_int(args[1], "START"), to_int(args[2], "END")
    old = read_lines(path)
    n = len(old) - (1 if old and old[-1] == "" else 0)
    if not (1 <= start <= end <= n):
        print("Lines %d-%d are not inside %s (1-%d). For new lines use insert FILE LINE." % (start, end, path, n))
        return
    if "--delete" in args:
        apply_lines(path, old, start, end, [], "Edited")
        return
    data = read_stdin() or text_from_args(args[3:])
    if data is None or data == "":
        print("No new text received. Put the new lines in a heredoc after the command: "
              "setlines %s %d %d <<'EOF', then the lines, then EOF on its own line. "
              "To remove lines add --delete." % (path, start, end))
        return
    apply_lines(path, old, start, end, data.split("\n"), "Edited")


def cmd_insert(args):
    """insert FILE LINE, text from a heredoc: inserts before LINE (use the last line + 1 to append)."""
    if len(args) < 2:
        print("Usage: insert FILE LINE with the new lines in a heredoc; they go before LINE "
              "(LINE = last line + 1 appends).")
        return
    path, note = resolve(args[0])
    if path is None:
        print(note)
        return
    line = to_int(args[1], "LINE")
    old = read_lines(path)
    n = len(old) - (1 if old and old[-1] == "" else 0)
    if not 1 <= line <= n + 1:
        print("LINE must be between 1 and %d for %s." % (n + 1, path))
        return
    data = read_stdin() or text_from_args(args[2:])
    if not data:
        print("No new text received. Put the lines in a heredoc: insert %s %d <<'EOF', the lines, EOF." % (path, line))
        return
    apply_lines(path, old, line, line - 1, data.split("\n"), "Inserted into")


def cmd_undo(args):
    """undo FILE: restores the file as it was before its last edit/insert."""
    if not args:
        print("Usage: undo FILE")
        return
    path, note = resolve(args[0])
    if path is None:
        print(note)
        return
    stack = os.path.join(STATE, "undo_" + path.replace("/", "__"))
    items = sorted(os.listdir(stack)) if os.path.isdir(stack) else []
    if not items:
        print("Nothing to undo for %s." % path)
        return
    last = os.path.join(stack, items[-1])
    shutil.copyfile(last, os.path.join(WS, path))
    os.remove(last)
    log("undo %s" % path)
    print("Restored %s to before its last edit (%d earlier edits can still be undone)." % (path, len(items) - 1))


# ----------------------------------------------------------------------------------------------- tests
import subprocess  # noqa: E402

PYTEST_ENV = dict(os.environ, PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
BASE = os.path.join(STATE, "base")


def sh(cmd, cwd=WS, timeout=60, env=None):
    try:
        r = subprocess.run(cmd, shell=isinstance(cmd, str), cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, env=env)
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        return 124, (out.decode("utf8", "replace") if isinstance(out, bytes) else out) + "\n[timed out]"


def changed_files():
    """Changed and new files of the working tree (relative paths), without our own scratch files."""
    code, out = sh(["git", "status", "--porcelain", "--untracked-files=all"])
    files = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        p = line[3:].strip().strip('"')
        if " -> " in p:
            p = p.split(" -> ")[1]
        if p.startswith(".adk_exec") or "__pycache__" in p or p.endswith(".pyc"):
            continue
        files.append((line[:2], p))
    return files


def time_left():
    try:
        start = float(open(os.path.join(SHARED, "start")).read())
    except (OSError, ValueError):
        return None
    return BUDGET - (time.time() - start)


def module_names(path):
    """Import names for a source file: pkg/sub/mod.py -> pkg.sub.mod (src/ layout handled)."""
    p = path[:-3] if path.endswith(".py") else path
    if p.startswith("src/"):
        p = p[4:]
    parts = p.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts), parts[-1] if parts else ""


def pick_tests(sources):
    """Existing test files most related to the changed source files: imports of the module, then file names."""
    tests = source_files(tests=True)
    score = collections.Counter()
    for src in sources:
        mod, stem = module_names(src)
        if not mod:
            continue
        pkg = mod.rsplit(".", 1)[0] if "." in mod else mod
        imp = re.compile(r"^\s*(from\s+%s\s+import|import\s+%s\b|from\s+%s\s+import\s+[^\n]*\b%s\b)"
                         % (re.escape(mod), re.escape(mod), re.escape(pkg), re.escape(stem)), re.M)
        for t, c in tests.items():
            if not os.path.basename(t).startswith("test") or t.endswith("conftest.py"):
                continue
            s = 0
            if imp.search(c):
                s += 5
            b = os.path.basename(t)[:-3]
            if stem and stem not in ("__init__", "utils", "main") and stem.strip("_") in b:
                s += 4
            if stem and re.search(r"\b%s\b" % re.escape(stem), c):
                s += 0.5
            if s:
                score[t] += s
    ranked = [t for t, _ in score.most_common()]
    return ranked[:2]


def has_timeout_plugin():
    try:
        import importlib.util
        return importlib.util.find_spec("pytest_timeout") is not None
    except Exception:
        return False


SLOW_JSON = os.path.join(SHARED, "slow.json")      # test ids that took SLOW_SECS or more in an earlier run of this task
SLOW_SECS = 1.5
DUR = re.compile(r"^(\d+\.\d+)s (?:call|setup|teardown)\s+(\S.*?)\s*$")


def slow_in(out):
    ids = []
    for line in out.splitlines():
        m = DUR.match(line)
        if m and float(m.group(1)) >= SLOW_SECS and m.group(2) not in ids:
            ids.append(m.group(2))
    return ids


def save_slow(ids):
    try:
        os.makedirs(SHARED, exist_ok=True)
        tmp = "%s.%d" % (SLOW_JSON, os.getpid())
        with open(tmp, "w") as f:
            json.dump(ids, f)
        os.replace(tmp, SLOW_JSON)
    except OSError:
        pass


def slow_ids():
    try:
        return list(json.load(open(SLOW_JSON)))
    except (OSError, ValueError):
        pass
    try:                                           # first use: what setup's suite run measured
        ids = slow_in(open(os.path.join(SHARED, "suite.out"), errors="replace").read())
    except OSError:
        ids = []
    save_slow(ids)
    return ids


def strip_durations(out):
    keep, skipping = [], False
    for line in out.splitlines():
        if re.match(r"=+ slowest .*durations =+$", line.strip()):
            skipping = True
            continue
        if skipping and (DUR.match(line) or not line.strip() or (line.startswith("(") and "durations" in line)):
            continue
        skipping = False
        keep.append(line)
    return "\n".join(keep)


def own_copy_env(cwd):
    """The environment for a test run in an attempt's copy (or the copy of the original code): that copy's packages
    first on the import path. Without it a repository whose package is found through the installed .pth or editable
    install (a src/ layout, or a tests folder without __init__.py) is imported from /workspace itself, which holds the
    patch of whichever attempt is furthest along (container test 2026-11-26, requests: tests in w2 ran w1's code)."""
    if os.path.realpath(cwd) == os.path.realpath(ROOT):
        return PYTEST_ENV
    paths = repro_paths(cwd) + ([os.environ["PYTHONPATH"]] if os.environ.get("PYTHONPATH") else [])
    return dict(PYTEST_ENV, PYTHONPATH=os.pathsep.join(paths))


def timed_pytest(head, tail, cwd, timeout):
    """Runs pytest (head + tail) without the tests known to be slow, unless one is asked for by its id; a run that
    reaches the time cap gets SIGINT, so pytest still prints its summary (exit code 124 as before)."""
    known = slow_ids()
    skip = [i for i in known if i not in tail][:80]
    code, out = 5, ""
    for desel in ([skip, []] if skip else [[]]):
        cmd = (["timeout", "-s", "INT", "-k", "5", str(timeout)] + head + ["--durations=40"]
               + ["--deselect=" + i for i in desel] + tail)
        code, out = sh(cmd, cwd=cwd, timeout=timeout + 15, env=own_copy_env(cwd))
        if not (desel and code == 5):              # every test asked for is a slow one: run them after all
            break
    found = [i for i in slow_in(out) if i not in known]
    if found:
        save_slow(known + found)
    return code, strip_durations(out)


def run_pytest(targets, cwd, timeout):
    head = ["python3", "-s", "-m", "pytest", "-q", "-rf", "--tb=short", "--no-header", "-p", "no:cacheprovider",
            "--import-mode=prepend"] + (["--timeout=10"] if has_timeout_plugin() else [])
    return timed_pytest(head, targets, cwd, timeout)


def run_pytest_old(targets, cwd, timeout):
    cmd = ["python3", "-s", "-m", "pytest", "-q", "-rf", "--tb=short", "--no-header", "-p", "no:cacheprovider",
           "--import-mode=prepend"] + (["--timeout=10"] if has_timeout_plugin() else []) + targets
    return sh(cmd, cwd=cwd, timeout=timeout, env=PYTEST_ENV)


def parse_failed(out):
    failed = []
    for m in re.finditer(r"^(?:FAILED|ERROR) (\S+)", out, re.M):
        if m.group(1) not in failed:
            failed.append(m.group(1))
    return failed


def summary_line(out):
    lines = [l for l in out.splitlines() if re.search(r"\d+ (passed|failed|error|skipped|deselected)|no tests ran", l)]
    return lines[-1].strip("= ") if lines else ""


def make_base():
    """The original code (HEAD) in /tmp/swe/base, for telling new failures from old ones."""
    if os.path.isdir(BASE) and os.listdir(BASE):
        return True
    os.makedirs(BASE, exist_ok=True)
    code, out = sh("git archive HEAD | tar -x -C %s" % BASE, timeout=60)
    return code == 0


def cmd_tests(args):
    """tests [TEST_FILE_OR_ID ...]: runs existing tests like the grader (python3 -m pytest, /workspace first).
    Without arguments it picks the test files most related to the changed source files. Failures are rerun on
    the original code, so it can say which ones your change caused."""
    left = time_left()
    budget = 90 if left is None else max(15, min(90, int(left) - 30))
    targets = [a for a in args if a.strip()]
    if not targets:
        srcs = [p for st, p in changed_files() if p.endswith(".py") and not is_test(p)]
        if not srcs:
            print("No changed source files yet. Give a test file, or edit the code first.")
            return
        targets = pick_tests(srcs)
        if not targets:
            print("Found no existing test file that uses %s. Run the issue's example with python3 instead, "
                  "or give a test file: tests TEST_FILE." % ", ".join(srcs))
            return
        print("Test files for %s: %s" % (", ".join(srcs), " ".join(targets)))
    code, out = run_pytest(targets, WS, budget)
    summ = summary_line(out)
    slow = set(slow_ids())                       # a failure that took over SLOW_SECS is a test that times out here
    timed = [f for f in parse_failed(out) if f in slow]
    failed = [f for f in parse_failed(out) if f not in slow]
    if code == 124:
        if not summ:
            print("Tests timed out after %d s. Run a single test file or test id instead." % budget)
            return
        print("Stopped after %d s (the rest of these tests is slow). Up to there: %s" % (budget, summ))
        if not failed:
            return
    elif code == 0:
        print("PASSED: %s" % (summ or "all tests passed"))
        return
    if code in (4, 5) or (not failed and code != 1) or (not summ and not failed and not timed):
        tail = "\n".join(out.strip().splitlines()[-15:])
        print("pytest could not run these tests (exit %d):\n%s" % (code, tail))
        return
    print("Result: %s" % summ)
    # v18: failures already in setup's suite run (/tmp/swe/suite.json) are old without a rerun; only the rest
    # are rerun on the original code.
    try:
        suite_failed = set(json.load(open(os.path.join(STATE, "suite.json"))).get("failed", []))
    except (OSError, ValueError):
        suite_failed = set()
    old = [f for f in failed if f in suite_failed]
    new = [f for f in failed if f not in suite_failed]
    left = time_left()
    if new and (left is None or left > 60) and make_base():
        ids = [f for f in new if "::" in f][:20] or new[:20]
        bcode, bout = run_pytest(ids, BASE, min(90, budget))
        bfailed = set(parse_failed(bout))
        if bcode not in (124, 4, 5):
            old += [f for f in new if f in bfailed]
            new = [f for f in new if f not in bfailed]
    if new:
        print("NEW FAILURES (these pass on the original code, so your change broke them):")
        for f in new[:10]:
            print("  " + f)
    if old:
        print("Already failing on the original code (not caused by you): %s" % ", ".join(old[:6]))
    if new:
        # the first new failure's short traceback
        blocks = re.split(r"\n_{3,} (.+?) _{3,}\n", out)
        for i in range(1, len(blocks) - 1, 2):
            if any(blocks[i].split("[")[0] in f for f in new[:1]) or i == 1:
                body = blocks[i + 1].strip().splitlines()
                print("\nFirst failure (%s):" % blocks[i])
                print("\n".join(body[-25:]))
                break
    else:
        print("No new failures." + (" (%d tests that time out in this sandbox are not counted.)" % len(timed) if timed else ""))


# ----------------------------------------------------------------------------------------------- review
def cmd_review(args):
    """review: your patch as the grader will take it, with red flags."""
    files = changed_files()
    if not files:
        print("No changes yet: the patch is empty.")
        return
    flags = []
    for st, p in files:
        full = os.path.join(WS, p)
        if is_protected(p):
            flags.append("%s is a test or config file: the grader drops it from your patch." % p)
        elif st.strip() == "??":
            flags.append("%s is a new file and will be part of your patch. Delete it if it is only a scratch "
                         "or test script (rm %s)." % (p, p))
        if p.endswith(".py") and os.path.isfile(full):
            try:
                ast.parse(open(full, encoding="utf8", errors="replace").read())
            except SyntaxError as e:
                flags.append("%s does not parse: %s at line %s." % (p, e.msg, e.lineno))
    code, diff = sh(["git", "diff", "--no-color", "--unified=2"])
    added = [l for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
    if any(re.match(r"^\+\s*(print\(|breakpoint\(|import pdb|pdb\.set_trace)", l) for l in added):
        flags.append("the diff adds print/breakpoint lines: remove debugging output unless the issue asks for it.")
    n_files = len(files)
    print("Patch: %d file%s, +%d/-%d lines." % (
        n_files, "s" if n_files != 1 else "",
        len(added), sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))))
    try:
        with open(os.path.join(STATE, "review_flags"), "w") as fh:
            fh.write(str(len(flags)))
    except OSError:
        pass
    for f in flags:
        print("FLAG: " + f)
    lines = diff.splitlines()
    print("\n".join(lines[:150]))
    if len(lines) > 150:
        print("... (%d more diff lines)" % (len(lines) - 150))
    for st, p in files:
        if st.strip() == "??" and not is_protected(p) and os.path.isfile(os.path.join(WS, p)):
            print("\nnew file %s (first lines):" % p)
            print(numbered(read_lines(p)[:15], 1))
    if not flags:
        print("\nNo flags. If the tests and the issue's example agree, call submit_patch.")


def cmd_pytest(args):
    """Installed as /usr/local/bin/pytest (shadows the console script; grading runs elsewhere with python3 -m pytest).
    Bare `pytest` imports the installed copy of the package, not /workspace, and whole-suite runs time out: run the
    given test files the way the grader does, and refuse runs without a test file."""
    pos = [a for a in args if not a.startswith("-")]
    dirs = [a for a in pos if os.path.isdir(os.path.join(WS, a.split("::")[0]))]
    if not pos or dirs:
        # whole-suite request: run the tests related to the change instead (same as the tests command)
        print("(pytest without a test file would run the whole suite, which takes minutes; running the tests "
              "related to your change instead)")
        cmd_tests([])
        return
    left = time_left()
    budget = 90 if left is None else max(15, min(90, int(left) - 30))
    extra = [a for a in args if a.startswith("-")]
    cmd = ["python3", "-s", "-m", "pytest", "-p", "no:cacheprovider", "--import-mode=prepend"]
    if not any(a.startswith("--tb") for a in extra):
        cmd.append("--tb=short")
    if has_timeout_plugin():
        cmd.append("--timeout=10")
    code, out = timed_pytest(cmd, args, WS, budget)
    lines = out.rstrip().splitlines()
    if len(lines) > 80:
        print("... (%d lines cut)" % (len(lines) - 80))
    print("\n".join(lines[-80:]))
    if code == 124:
        print("Timed out after %d s: run fewer tests." % budget)



def cmd_grep(args):
    """Installed as /usr/local/bin/grep: runs the real grep unchanged, then notes a repeat of the same search over
    the same files (A2b smoke: one task ran the same grep 24 times)."""
    real = "/usr/bin/grep" if os.path.exists("/usr/bin/grep") else "/bin/grep"
    sys.stdout.flush()
    rc = subprocess.call([real] + args)
    paths = [a for a in args[1:] if not a.startswith("-") and os.path.exists(a)]
    if paths:
        sigs = " ".join(file_sig(os.path.relpath(os.path.abspath(p), WS)) for p in paths[:5])
        key = "grep %s %s %s" % (os.getcwd(), " ".join(args), sigs)
        if seen_before(key):
            sys.stderr.write("(note: you ran exactly this grep before and the files have not changed, so the "
                             "result is the same as in your history; use it)\n")
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)   # keep grep's exit code (the __main__ wrapper would turn SystemExit(1) into "failed")

# ----------------------------------------------------------------------------------------------- repro (v19)
# The issue's own example, and nothing else: `repro <<'EOF' ... EOF` saves the code to /tmp/repro.py and runs it on
# the unchanged code (the clean HEAD copy, with the repository first on sys.path: plain python3 on a script in /tmp
# imports the installed release instead). `repro` alone runs it again, also on the changed code, and says what
# changed. The agent is never asked to write a script of its own (agent-written repros: 6-11 valid of ~100).
REPRO = TMP + ("/repro_%s.py" % TREE if TREE else "/repro.py")
REPRO_JSON = os.path.join(STATE, "repro.json")
REPRO_CWD = os.path.join(STATE, "repro_cwd")
REPRO_TIMEOUT = 20
REPRO_SAVES = 3
NET_TYPES = {"ConnectionError", "ConnectTimeout", "ConnectError", "MaxRetryError", "NewConnectionError", "gaierror",
             "URLError", "SSLError", "ProxyError", "ReadTimeout", "ConnectionRefusedError", "NameResolutionError"}
NET_MSG = re.compile(r"Name or service not known|Temporary failure in name resolution|Max retries exceeded|"
                     r"Network is unreachable|Connection refused|nodename nor servname|No address associated", re.I)
REPRO_WRAPPER = r"""
import sys, os, json, runpy, traceback, threading
copy, script, outp = sys.argv[1], sys.argv[2], sys.argv[3]
sys.argv = [script]
pref = copy.rstrip("/") + "/"
calls = {}
order = []
entries = []
def prof(frame, event, arg):
    if event == "call":
        co = frame.f_code
        fn = co.co_filename
        if fn.startswith(pref):
            k = (fn[len(pref):], getattr(co, "co_qualname", co.co_name))
            if k not in calls:
                order.append(k)
            calls[k] = calls.get(k, 0) + 1
            b = frame.f_back
            if b is not None and b.f_code.co_filename == script and k not in entries:
                entries.append(k)
info = {"exc": None}
code = 0
sys.setprofile(prof)
threading.setprofile(prof)
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit as e:
    sys.setprofile(None)
    code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
except BaseException as e:
    sys.setprofile(None)
    frames = traceback.extract_tb(e.__traceback__)
    last = frames[-1] if frames else None
    mine = [f for f in frames if f.filename == script]
    repo = [f for f in frames if f.filename.startswith(pref)]
    syntax = isinstance(e, SyntaxError) and getattr(e, "filename", None) == script
    info["exc"] = {"type": type(e).__name__, "msg": str(e)[:300],
                   "in_script": bool(syntax or (last is not None and last.filename == script)),
                   "syntax": bool(syntax), "script_line": (e.lineno or 0) if syntax else (mine[-1].lineno if mine else 0),
                   "module": getattr(e, "name", None) if isinstance(e, ImportError) else None,
                   "last": "script" if (syntax or last is None or last.filename == script) else
                           "repo" if last.filename.startswith(pref) else "other",
                   "last_file": last.filename if last is not None else "",
                   "where": [repo[-1].filename[len(pref):], repo[-1].name, repo[-1].lineno] if repo else None}
    shown = [f for f in frames if "runpy" not in f.filename and f.filename != "<string>"
             and not f.filename.endswith("_repro_wrapper.py")]
    def one(f):
        src = (f.line or "").strip().splitlines()
        name = f.filename[len(pref):] if f.filename.startswith(pref) else f.filename
        return '  File "%s", line %s, in %s\n%s' % (name, f.lineno, f.name, "    %s\n" % src[0][:160] if src else "")
    last_line = "".join(traceback.format_exception_only(type(e), e)).strip().splitlines()
    sys.stderr.write("Traceback (most recent call last):\n" + ("  ...\n" if len(shown) > 5 else "")
                     + "".join(one(f) for f in shown[-5:]) + "\n".join(l[:300] for l in last_line[:3]) + "\n")
    code = 1
finally:
    sys.setprofile(None)
    threading.setprofile(None)
try:
    with open(outp, "w") as f:
        json.dump({"calls": [[a, b, calls[(a, b)]] for (a, b) in order], "entries": [list(k) for k in entries],
                   "exc": info["exc"]}, f)
except Exception:
    pass
try:
    sys.stdout.flush(); sys.stderr.flush()
except Exception:
    pass
os._exit(code)
"""


def repro_paths(copy):
    return ([os.path.join(copy, "src")] if os.path.isdir(os.path.join(copy, "src")) else []) + [copy]


def repro_run(copy):
    """Run REPRO against the code in copy (its packages first on sys.path), from an empty scratch folder so the
    example cannot write into the repository. {kind, rc, out, exc, calls, entries}"""
    wrap, outp = os.path.join(STATE, "_repro_wrapper.py"), os.path.join(STATE, "_repro_out.json")
    os.makedirs(REPRO_CWD, exist_ok=True)
    with open(wrap, "w") as f:
        f.write(REPRO_WRAPPER)
    try:
        os.remove(outp)
    except OSError:
        pass
    env = dict(os.environ, PYTHONPATH=":".join(repro_paths(copy)), PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1",
               PYTHONDONTWRITEBYTECODE="1", COLUMNS="100", TERM="dumb", NO_COLOR="1")
    code, out = sh(["timeout", str(REPRO_TIMEOUT), "python3", "-s", wrap, copy, REPRO, outp], cwd=REPRO_CWD,
                   timeout=REPRO_TIMEOUT + 10, env=env)
    try:
        data = json.load(open(outp))
    except (OSError, ValueError):
        data = {}
    r = {"rc": code, "out": repro_norm(out, copy), "exc": data.get("exc"),
         "calls": [c for c in data.get("calls", []) if not is_test(c[0])],
         "entries": [e for e in data.get("entries", []) if not is_test(e[0])]}
    r["kind"], r["why"] = repro_kind(r, copy)
    return r


def repro_norm(text, copy):
    t = text.replace(copy.rstrip("/") + "/", "").replace(copy, "")
    t = re.sub(r"0x[0-9a-fA-F]{4,}", "0x?", t)
    t = re.sub(r"\b\d+\.\d+ ?(s|ms|seconds)\b", "?s", t)
    return t.strip()


def repro_kind(r, copy):
    """(kind, short reason). FAILS and CLEAN are usable; TIMEOUT, NET, ENV and COPY mean the example is no check."""
    exc = r["exc"] or {}
    if r["rc"] in (124, 137, -9) and not exc:
        return "TIMEOUT", "it did not finish in %d s" % REPRO_TIMEOUT
    if exc:
        typ, msg = exc.get("type", ""), exc.get("msg", "")
        if exc.get("syntax"):
            return "COPY", "%s at line %s" % (typ, exc.get("script_line"))
        if typ in NET_TYPES or NET_MSG.search(msg) or NET_MSG.search(r["out"][-600:]):
            return "NET", "it needs the network"
        short = ("%s: %s" % (typ, msg.splitlines()[0] if msg else "")).rstrip(": ")[:140]
        if typ in ("ModuleNotFoundError", "ImportError") and exc.get("module"):
            top = exc["module"].split(".")[0]
            if not any(os.path.exists(os.path.join(p, top)) or os.path.exists(os.path.join(p, top + ".py"))
                       for p in repro_paths(copy)):
                return "ENV", "it cannot import from %s here (%s)" % (top, short)
        if exc.get("last") == "other" and not exc.get("where"):
            return "ENV", "it fails inside another package before it reaches this repository's code (%s)" % short
        return "FAILS", short
    if r["rc"] != 0:
        return "FAILS", "exit code %s" % r["rc"]
    return "CLEAN", ""


def repro_tail(r, n):
    lines = r["out"].splitlines()
    return ("... (%d lines cut)\n" % (len(lines) - n) if len(lines) > n else "") + "\n".join(
        l[:200] for l in lines[-n:])


def repro_state():
    try:
        s = json.load(open(REPRO_JSON))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def stdin_code():
    """Code from a heredoc, or None. Never blocks: a stdin that offers nothing within a moment is not a heredoc."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return None
        import select
        if not select.select([sys.stdin], [], [], 0.5)[0]:
            return None
        data = sys.stdin.read()
    except Exception:
        return None
    lines = data.split("\n")
    while lines and (not lines[0].strip() or lines[0].strip().startswith("```")):
        lines.pop(0)
    while lines and (not lines[-1].strip() or lines[-1].strip().startswith("```")):
        lines.pop()
    return "\n".join(lines) + "\n" if lines else None


NO_CHECK = {"TIMEOUT": "It did not finish in %d s (it may start a server or wait for input)" % REPRO_TIMEOUT,
            "NET": "It needs the network, and this sandbox is offline",
            "ENV": "The example does not fit the packages installed here"}


def cmd_repro(args):
    """repro <<'EOF' ... EOF: save the issue's own example and run it on the unchanged code.
    repro: run the saved example again; with source changes also on the changed code, and compare."""
    state = repro_state()
    code = stdin_code()
    if code is None and args and os.path.isfile(args[0]) and args[0].endswith(".py") \
            and os.path.abspath(args[0]) != REPRO:
        code = open(args[0], encoding="utf8", errors="replace").read()
    if code is not None:
        if state.get("saves", 0) >= REPRO_SAVES and os.path.isfile(REPRO):
            print("The example was already saved %d times; running the saved one. Do not rewrite it: go on with "
                  "the fix." % REPRO_SAVES)
        else:
            with open(REPRO, "w") as f:
                f.write(code)
            state = {"saves": state.get("saves", 0) + 1}
    if not os.path.isfile(REPRO):
        print("No example saved. Only if the issue itself contains a Python example: run repro <<'EOF', then that "
              "code copied exactly, then EOF. If the issue has none, skip this step and find the code; do not write "
              "an example yourself.")
        return
    src_changed = [p for st, p in changed_files() if not is_protected(p)]
    base = state.get("base")
    fresh = base is None
    if fresh:
        have_base = make_base()
        if not have_base and src_changed:
            print("Could not make a copy of the unchanged code; running the example on your changed code only.")
            mine = repro_run(WS)
            print("=== The issue's example WITH YOUR CHANGE: %s" % (
                "runs without error" if mine["kind"] == "CLEAN" else mine["kind"] + " " + mine["why"]))
            print(repro_tail(mine, 15) or "(no output)")
            return
        base = repro_run(BASE if have_base else WS)
        state["base"] = {k: base[k] for k in ("kind", "why", "rc", "out", "exc")}
        state["base"]["calls"] = len(base["calls"])
    kind, why = base["kind"], base.get("why", "")
    if not fresh and not src_changed and kind in ("FAILS", "CLEAN"):
        print("=== The issue's example on the unchanged code: %s. Nothing has changed since, so the result is the "
              "one in your history above. Make your fix, then run repro again."
              % ("FAILS with " + why if kind == "FAILS" else "runs without error"))
        return
    if fresh or not src_changed:
        head = "=== The issue's example on the unchanged code: "
        if kind == "FAILS":
            print(head + "FAILS with " + why)
        elif kind == "CLEAN":
            print(head + "runs without error" + (" and prints:" if base["out"] else " and prints nothing"))
        elif kind == "COPY":
            print(head + "the saved code does not parse (%s)" % why)
        else:
            print(head + "cannot be used here: " + why)
        tail = repro_tail(base, 14 if kind in ("FAILS", "CLEAN") else 4)
        if tail:
            print(tail)
        exc = base.get("exc") or {}
        if kind == "FAILS" and exc.get("where"):
            print("Raised in %s, in %s (line %s)." % tuple(exc["where"]))
        if fresh and kind in ("FAILS", "CLEAN") and base.get("entries") is not None and isinstance(base.get("calls"), list):
            ent = ["%s %s" % (f, q) for f, q in base["entries"] if q != "<module>" and "<locals>" not in q][:5]
            if base["calls"]:
                print("It ran %d repository functions%s." % (
                    len(base["calls"]), "; the example calls these directly: " + "; ".join(ent) if ent else ""))
    else:
        print("=== The issue's example on the unchanged code: %s" % (
            "FAILS with " + why if kind == "FAILS" else "runs without error" if kind == "CLEAN" else "cannot be used"))
    with open(REPRO_JSON, "w") as f:
        json.dump(state, f)
    if kind == "COPY":
        print("So it is not an exact copy of the example. Run repro <<'EOF' again with the example copied exactly, "
              "or go on and find the code.")
        return
    if kind in NO_CHECK:
        print("%s, so it is no check for this task. Go on: find the code, and do not run repro again." % NO_CHECK[kind])
        return
    if not src_changed:
        if kind == "FAILS":
            print("This failure is your starting point: find the code that causes it. After your fix, run repro "
                  "again (no arguments) to see whether it is gone.")
        elif base["out"]:
            print("Compare these values with what the issue expects: the difference is what to fix. After your fix, "
                  "run repro again (no arguments) to see what changed.")
        else:
            print("So by itself it does not show the problem (it may need a request or a call that the issue only "
                  "describes). Go on: find the code.")
        return
    mine = repro_run(WS)
    if kind == "CLEAN" and not base["out"] and mine["kind"] == "CLEAN" and not mine["out"]:
        print("With your change it still runs without error and prints nothing: this example does not show the "
              "problem by itself, so it is no check. Use tests.")
        return
    ch = changed_functions()
    hit = sorted(q for p, q in ch if (p, q) in {(c[0], c[1].replace(".<locals>", "")) for c in mine["calls"]})
    ran = ("Your changed code ran (%s)" % ", ".join(hit[:4])) if hit else \
        "Your changed code did not run in this example (%s)" % ", ".join(sorted(q for p, q in ch)[:4])
    head = "=== WITH YOUR CHANGE: "
    if mine["kind"] in NO_CHECK or mine["kind"] == "COPY":
        print(head + "the example could not run (%s)." % mine["why"])
        print(repro_tail(mine, 10))
    elif kind == "FAILS" and mine["kind"] == "CLEAN":
        print(head + "it no longer fails" + (" and prints:" if mine["out"] else "."))
        if mine["out"]:
            print(repro_tail(mine, 6))
        print("Check that this is what the issue expects, then run tests.")
    elif kind == "FAILS" and mine["why"] == why:
        print(head + "STILL FAILS the same way (%s)." % why)
        print(ran + (": the change does not fix this case yet." if hit else
                     ": the cause may be in other code, see where it is raised above."))
    elif kind == "FAILS":
        print(head + "it fails differently: " + mine["why"])
        print(repro_tail(mine, 12))
        exc = mine.get("exc") or {}
        if exc.get("where"):
            print("Raised in %s, in %s (line %s)." % tuple(exc["where"]))
    elif mine["kind"] == "FAILS":
        print(head + "it now FAILS with " + mine["why"] + " (it ran without error before your change):")
        print(repro_tail(mine, 12))
    elif mine["out"] == base["out"]:
        print(head + "same output as on the unchanged code. " + ran + ".")
    else:
        import difflib
        d = list(difflib.unified_diff(base["out"].splitlines(), mine["out"].splitlines(), "unchanged", "changed",
                                      lineterm="", n=1))
        print(head + "the output changed. Check that the new output is what the issue expects:")
        print("\n".join(l[:200] for l in d[2:26]))


def changed_functions():
    """{(path, qualname)} of the functions/classes around the changed lines of changed source files."""
    out = set()
    for st, p in changed_files():
        if not p.endswith(".py") or is_protected(p):
            continue
        code, diff = sh(["git", "diff", "-U0", "--no-color", "HEAD", "--", p])
        lines = set()
        for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
            a, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            lines.update(range(a, a + max(n, 1)))
        defs = defs_of(p)
        for ln in lines:
            e = enclosing(defs, ln)
            out.add((p, e[2].split(" ", 1)[1] if e else "<module>"))
    return out


# ----------------------------------------------------------------------------------------------- restart (v20)
# A task whose first edit has not landed 2 minutes into an attempt is almost never resolved (v18 r2 and A4: resolved
# tasks land it 30 s (median) to ~95 s after the coder starts), and in its long history the model's next edit fails
# again (matching edit 4% vs 88% of edits in a fresh history). The agent has include_contents none, so a plain text
# reply -> harness nudge -> it starts again knowing only its prompt (with the issue). When an attempt is 2 minutes old
# and no source file is changed, the helper commands refuse once or twice and ask for the reply RESTART (replayed on 40
# stuck decisions: 72% reply it at once). setup.py, always the first call, then prints `resume`: what was searched and
# viewed, what is changed, and the next step.
RESTART_JSON = os.path.join(STATE, "restart.json")
ATTEMPT = os.path.join(STATE, "attempt")
CALLS = os.path.join(STATE, "calls")
ATTEMPT_SECS = 120          # an attempt may run this long without a landed source edit
RESTART_MIN_LEFT = 150      # no restart with less time than this left
RESTART_MAX = 3
REFUSAL = ("This attempt is over: no edit has landed for 2 minutes, so the commands are switched off. Do not call "
           "any tool. Reply with the single word RESTART to start again with a clean history and a summary of what "
           "you found and changed.")
# v21: also after a landed edit. On the 24 tasks that any of 7 recent runs solved, the runs that missed them ended in
# an edit loop after a first landed edit in about 2 tasks per run ("FIX, time limit, 12-33 failed edits": fastapi_14303,
# requests_6644/7205/7315/7427, rich_3518, rich_3882 ...). The source is then changed, so v20's rule never fired.


class Tee:
    """stdout that also keeps what was printed (the tests' verdict goes into the restart summary)"""

    def __init__(self, out):
        self.out, self.parts = out, []

    def write(self, s):
        self.parts.append(s)
        return self.out.write(s)

    def flush(self):
        self.out.flush()

    def text(self):
        return "".join(self.parts)


def save_verdict(out):
    v = ""
    m = re.search(r"^NEW FAILURES[^\n]*\n((?:  \S[^\n]*\n?){1,3})", out, re.M)
    if m:
        v = "NEW FAILURES (pass without your change): " + ", ".join(x.strip()[:90] for x in m.group(1).strip().split("\n"))
    elif re.search(r"^PASSED:", out, re.M):
        v = "passed"
    elif "No new failures" in out:
        v = "no new failures (the failing tests already failed before your change)"
    elif "timed out" in out:
        v = "timed out"
    elif "could not run" in out:
        v = "could not run"
    try:
        with open(os.path.join(STATE, "tests_verdict"), "w") as f:
            f.write(v)
    except OSError:
        pass


def restart_state():
    try:
        s = json.load(open(RESTART_JSON))
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_restart(s):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(RESTART_JSON, "w") as f:
            json.dump(s, f)
    except OSError:
        pass


def attempt_age():
    try:
        return time.time() - float(open(ATTEMPT).read())
    except (OSError, ValueError):
        return None


def new_attempt():
    """A new attempt starts now: its 2 minutes run again, and nothing counts as already seen (the history is new)."""
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(ATTEMPT, "w") as f:
            f.write(str(time.time()))
        for name in ("seen",):
            try:
                os.remove(os.path.join(STATE, name))
            except OSError:
                pass
    except OSError:
        pass
    s = restart_state()
    s["pending"], s["refusals"] = False, 0
    save_restart(s)


def restart_gate():
    """True (and the refusal is printed) when this command must not run because the attempt is over."""
    sm = os.path.join(STATE, "submit_mode")
    if os.path.exists(sm):                  # resumed with the work finished: nothing to look at until a file changes
        src = [p for st, p in changed_files() if not is_protected(p) and os.path.exists(os.path.join(WS, p))]
        if src and max(os.path.getmtime(os.path.join(WS, p)) for p in src) <= os.path.getmtime(sm):
            print("Your change is already made, tested and reviewed. Do not look at it again: call submit_patch now.")
            return True
        try:
            os.remove(sm)
        except OSError:
            pass
    if TREE:                                # v24: an attempt has no restarts; its time and its calls end it
        left = time_left()
        # v24e: once another attempt has finished cleanly (review without flags), this one gets GRACE more seconds.
        # On 330 two-attempt tasks: mean session -42 s at 90 s grace, and none of the 91 resolved tasks had its
        # submitted patch come from an attempt still working at that point.
        if GRACE:
            done_at = [os.path.getmtime(f) for f in (os.path.join(TMP + "/swe_" + t, "submit_mode") for t in TREES if t != TREE)
                       if os.path.exists(f)]
            if done_at and time.time() > min(done_at) + GRACE and not os.path.exists(os.path.join(STATE, "submit_mode")):
                try:
                    open(os.path.join(STATE, "timeup"), "w").close()
                except OSError:
                    pass
                print(OTHER_DONE)
                return True
        if left is not None and left < TWIN_STOP:
            try:
                open(os.path.join(STATE, "timeup"), "w").close()
            except OSError:
                pass
            print(TIME_UP)
            return True
        try:
            n_calls = sum(1 for _ in open(CALLS))
        except OSError:
            n_calls = 0
        if n_calls >= TWIN_CALLS:
            print(CALLS_UP)
            return True
        return False
    s = restart_state()
    if s.get("pending"):
        if s.get("refusals", 0) < 2:
            s["refusals"] = s.get("refusals", 0) + 1
            save_restart(s)
            print(REFUSAL)
            return True
        new_attempt()                       # asked twice and still called: serve it, as a new attempt with the summary
        try:
            cmd_resume(["--brief"])
        except Exception:
            pass
        return False
    age, left = attempt_age(), time_left()
    if age is None or left is None or age < ATTEMPT_SECS or left < RESTART_MIN_LEFT:
        return False
    if s.get("used", 0) >= RESTART_MAX:
        return False
    src = [os.path.join(WS, p) for st, p in changed_files() if not is_protected(p)]
    mt = [os.path.getmtime(f) for f in src if os.path.exists(f)]
    if mt:
        # with a change in place, tests, review and repro count as progress too (bench24 r1: the slow requests suite
        # ran past the 2 minutes and three finished tasks were asked to restart)
        mt += [os.path.getmtime(os.path.join(STATE, n)) for n in ("tested", "reviewed", "reproed")
               if os.path.exists(os.path.join(STATE, n))]
        if time.time() - max(mt) < ATTEMPT_SECS:         # an edit landed or a check ran in the last 2 minutes
            return False
    s.update(pending=True, refusals=1, used=s.get("used", 0) + 1)
    save_restart(s)
    print(REFUSAL)
    return True


def log_call(cmd, args):
    if cmd not in ("search", "view", "tests", "review", "repro"):
        return
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(CALLS, "a") as f:
            f.write(json.dumps([round(time.time()), cmd, args[:8]]) + "\n")
    except OSError:
        pass


def cmd_resume(args):
    """resume: where the task stands, from the files in /tmp/swe and git, for an agent that starts with a clean
    history. Printed by setup.py on every run after the first."""
    brief = "--brief" in args
    if attempt_over():                      # nothing to go on with: a summary would only invite more calls
        print(COMPLETE)
        return
    left = time_left()
    used = 0 if left is None else BUDGET - left
    calls = []
    try:
        for line in open(CALLS):
            try:
                calls.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    print("=== Where this task stands (%dm%02ds of %s used). Your history was cleared; this is what you did so far:"
          % (used // 60, used % 60, BUDGET_LABEL))
    searches = []
    for t, c, a in calls:
        if c == "search" and a:
            q = " ".join(a)[:80]
            if q not in searches:
                searches.append(q)
    if searches:
        print("Searched: " + "; ".join(searches[-4:]))
    views = collections.OrderedDict()            # file -> [count, last (a, b) or None]
    last_view = None
    for t, c, a in calls:
        if c != "view" or not a:
            continue
        path, _ = resolve(a[0])
        if not path:
            continue
        v = views.setdefault(path, [0, None])
        v[0] += 1
        if len(a) >= 3 and a[1].isdigit() and a[2].isdigit():
            v[1] = (int(a[1]), int(a[2]))
            last_view = (path, int(a[1]), int(a[2]))
    if views:
        top = sorted(views.items(), key=lambda kv: -kv[1][0])[:3]
        print("Viewed: " + "; ".join("%s%s (%d time%s)" % (
            f, " lines %d-%d" % v[1] if v[1] else "", v[0], "s" if v[0] != 1 else "") for f, v in top))
    src = [p for st, p in changed_files() if not is_protected(p)]
    hint = None
    if src:
        code, stat = sh(["git", "diff", "--numstat", "HEAD", "--"] + src[:5])
        counts = {l.split("\t")[2]: "+%s -%s" % tuple(l.split("\t")[:2]) for l in stat.splitlines() if l.count("\t") == 2}
        print("Changed so far: %s." % ", ".join("%s (%s)" % (f, counts[f]) if f in counts else f for f in src[:5]))
        last_change = max([os.path.getmtime(os.path.join(WS, p)) for p in src if os.path.exists(os.path.join(WS, p))]
                          or [0])

        def flag(name):
            f = os.path.join(STATE, name)
            return os.path.exists(f) and os.path.getmtime(f) >= last_change
        try:
            verdict = open(os.path.join(STATE, "tests_verdict")).read().strip()
        except OSError:
            verdict = ""
        if not flag("tested"):
            print("The tests have not run since the last change.")
            hint = "next: run_command with command tests"
        elif verdict.startswith(("NEW FAILURES", "could not run")):
            print("Tests after the last change: %s." % verdict)
            hint = ("next: run_command with command tests to see what fails, then view the changed lines and fix "
                    "them with one small edit_file")
        elif not flag("reviewed"):
            print("Tests after the last change: %s." % (verdict or "ran"))
            hint = "next: run_command with command review, then submit_patch"
            if restart_state().get("used") and not brief:
                # v23: restarted while still editing after a landed edit (the first edit was incomplete and the next
                # ones kept failing): look at the change again with a clean history before finishing
                code, d0 = sh(["git", "diff", "-U0", "--no-color", "HEAD", "--", src[0]])
                m = re.search(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", d0, re.M)
                if m:
                    a = max(1, int(m.group(1)) - 12)
                    b = int(m.group(1)) + int(m.group(2) or 1) + 12
                    hint = ("next: run_command with command view %s %d %d (your change): if it does not yet do "
                            "everything the issue asks, fix it with one small edit_file; if it does, run_command with "
                            "command review, then submit_patch" % (src[0], a, b))
        else:
            print("The tests and review ran after the last change: the work is finished.")
            hint = "next: call submit_patch now"
            try:
                open(os.path.join(STATE, "submit_mode"), "w").close()
            except OSError:
                pass
    else:
        print("No source file is changed yet%s." % (
            ": the edits you sent did not apply" if restart_state().get("used") else ""))
        if last_view:
            hint = ("next: run_command with command view %s %d %d; then make the fix with one edit_file whose old_string "
                    "is one to three whole lines copied exactly from that output" % last_view)
        elif views:
            hint = "next: run_command with command view %s; then view the function to change and edit it" % list(views)[-1]
        else:
            hint = "next: find the code: run_command with command search and 2-8 names from the issue"
    if os.path.isfile(REPRO) and not brief:
        print("The issue's example is saved: run_command with command repro runs it again.")
    if left is not None and left < 90:
        hint = "time is almost up: call submit_patch now"
    if not brief:
        print("[%s]" % hint)


COMMANDS = {"search": cmd_search, "view": cmd_view, "edit": cmd_edit, "setlines": cmd_edit, "insert": cmd_insert, "undo": cmd_undo,
            "tests": cmd_tests, "review": cmd_review, "pytest": cmd_pytest, "grep": cmd_grep, "repro": cmd_repro, "resume": cmd_resume}


def file_sig(path):
    try:
        st = os.stat(os.path.join(WS, path))
        return "%d:%d" % (st.st_mtime_ns, st.st_size)
    except OSError:
        return "-"


def seen_before(key, allow=0):
    """True when the same call with the same file state was answered before, more than `allow` times (loop guard,
    guide P4)."""
    p = os.path.join(STATE, "seen")
    try:
        lines = open(p).read().split("\n")
    except OSError:
        lines = []
    if lines.count(key) > allow:
        return True
    if key in lines and allow:
        try:
            with open(p, "a") as f:
                f.write(key + "\n")
        except OSError:
            pass
        return False
    if key in lines:
        return True
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(p, "a") as f:
            f.write(key + "\n")
    except OSError:
        pass
    return False


def repeat_guard(cmd, args):
    if cmd == "view" and args:
        path, _ = resolve(args[0])
        if path and seen_before("view %s %s" % (" ".join(args), file_sig(path)), allow=2):
            print("You viewed exactly this three times and %s has not changed. To change these lines, send edit_file "
                  "with an old_string of one to three whole lines copied from the last output; otherwise view a "
                  "different range." % path)
            return True
    if cmd == "search" and args:
        if seen_before("search " + " ".join(sorted(args))):
            print("You already ran this search; its result is in your history above. Search other words, "
                  "or view a function it listed.")
            return True
    return False


def status_line():
    left = time_left()
    if left is None:
        return
    used = BUDGET - left
    src_changed = any(not is_protected(p) for st, p in changed_files())
    last_change = max([os.path.getmtime(os.path.join(WS, p)) for st, p in changed_files()
                       if os.path.exists(os.path.join(WS, p))] or [0])

    def flag(name):
        f = os.path.join(STATE, name)
        return os.path.exists(f) and os.path.getmtime(f) >= last_change
    tested = flag("tested")
    reviewed = flag("reviewed")
    # v19: the issue's example failed on the unchanged code and was not run again since the last change
    again = src_changed and (repro_state().get("base") or {}).get("kind") == "FAILS" and not flag("reproed")
    if left < 90:
        hint = "time is almost up: call submit_patch now"
    elif not src_changed and (attempt_age() or 0) >= 75:
        hint = "no edit yet: make the fix now with one small edit_file"
    elif again:
        hint = "next: run_command with command repro (the issue's example again), then tests"
    elif src_changed and not tested:
        hint = "next: run_command with command tests"
    elif src_changed and tested and not reviewed:
        # v19: "next: review, then submit_patch" made the model send review as a tool call, which the harness cannot
        # parse (v18 r2: 11 of its 33 malformed-call tasks slipped right here). Replayed on 90 real decisions:
        # not a valid call 9% with the old wording, 3% with this one.
        hint = "next: run_command with command review, then submit_patch"
    elif src_changed and reviewed:
        try:
            flags = int(open(os.path.join(STATE, "review_flags")).read() or 0)
        except (OSError, ValueError):
            flags = 0
        hint = "next: fix the FLAG lines above, then call submit_patch" if flags else "next: call submit_patch now"
        if TREE and not flags:
            try:
                open(os.path.join(STATE, "submit_mode"), "w").close()
            except OSError:
                pass
    else:
        hint = "find the code"
    if VIEW_NOTE:
        hint = hint + "; " + VIEW_NOTE
    if LINE_NOTE and left >= 90:
        hint = LINE_NOTE
    print("[%dm%02ds of %s used; %s]" % (used // 60, used % 60, BUDGET_LABEL, hint))


def run_main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("Commands: " + ", ".join(COMMANDS))
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "resume":
        os.chdir(WS)
        cmd_resume(args)
        return
    try:
        if restart_gate():                 # v20: the attempt is over, the command does not run
            return
    except Exception:
        pass
    if cmd == "grep":
        cmd_grep(args)
        return
    os.chdir(WS)
    log_call(cmd, args)
    tee = None
    if cmd in ("tests", "pytest"):
        tee = Tee(sys.stdout)
        sys.stdout = tee
    try:
        if not repeat_guard(cmd, args):
            COMMANDS[cmd](args)
            if tee is not None:
                save_verdict(tee.text())
            if cmd in ("tests", "review", "pytest"):
                open(os.path.join(STATE, "reviewed" if cmd == "review" else "tested"), "w").close()
            if cmd == "repro":
                open(os.path.join(STATE, "reproed"), "w").close()
            if cmd in ("edit", "insert", "undo"):
                for f in ("tested", "reviewed"):
                    try:
                        os.remove(os.path.join(STATE, f))
                    except OSError:
                        pass
    finally:
        if tee is not None:
            sys.stdout = tee.out
        try:
            sys.stdout.flush()
            status_line()
        except Exception:
            pass


# ------------------------------------------------------------------------------- v24: two attempts, one patch
# attempt N works in /workspace/wN (its own repository copy, state in /tmp/swe_wN). After each of its commands,
# publish() keeps /workspace itself holding the patch of the attempt that is furthest along (the harness grades the
# diff of /workspace when the time runs out). The picker then runs `pick` and, when the attempts disagree, `choose`.
PATH_TOKEN = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.[A-Za-z]{1,5})(?![\w/-])")
ROOT_JSON = os.path.join(SHARED, "root.json")
EMPTY_SHA = hashlib.sha1(b"").hexdigest()


def own_path(a, cmd):
    """An argument with an attempt folder in front -> the path inside this attempt's copy."""
    for t in TREES:
        for lead in (ROOT + "/" + t + "/", "./" + t + "/", t + "/"):
            if a.startswith(lead):
                r = a[len(lead):]
                return os.path.join(WS, r) if cmd == "grep" else r
    return a


def twin_text(text, cmd):
    """What an attempt reads: file paths with its folder in front (edit_file needs them that way), commands with the
    cd in front, and DONE instead of submit_patch. File text shown by view (between RAW0 and RAW1) is not touched."""
    cache = {}

    def fix(m):
        tok = m.group(1)
        for lead in ("", "a/", "b/"):
            if not tok.startswith(lead):
                continue
            p = tok[len(lead):]
            if p.startswith(PFX):
                return tok
            ok = cache.get(p)
            if ok is None:
                ok = cache[p] = os.path.isfile(os.path.join(WS, p))
            if ok:
                return lead + PFX + p
        return tok

    out = []
    for part in re.split("(\x01.*?\x02)", text, flags=re.S):
        if part.startswith("\x01"):
            out.append(part[1:-1])
            continue
        lines = part.split("\n")
        for i, line in enumerate(lines):
            if cmd == "review" and line[:1] in ("+", "-", " ") and not line.startswith(("+++ ", "--- ")):
                continue                                    # diff body: code
            m = re.match(r"^([^\s:]+)([:-]\d+[:-])", line) if cmd == "grep" else None
            if m:
                lines[i] = PATH_TOKEN.sub(fix, m.group(1)) + line[m.end(1):]
            else:
                lines[i] = PATH_TOKEN.sub(fix, line)
        part = "\n".join(lines)
        part = part.replace("run_command with command ", "run_command with command cd %s && " % TREE)
        if not SELF_SUBMIT:
            part = part.replace("call submit_patch", DONE_TEXT).replace("submit_patch", DONE_TEXT)
        out.append(part)
    return "".join(out)


def git_out(args, cwd, env=None, timeout=60):
    try:
        # quotepath off: names with non-ASCII letters come back as they are, not as "\303\274..." escapes
        r = subprocess.run(["git", "-c", "core.quotepath=off"] + args, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, env=env, errors="replace")
        return r.returncode, r.stdout
    except (subprocess.TimeoutExpired, OSError):
        return 1, ""


def sha(text):
    return hashlib.sha1(text.encode("utf8", "replace")).hexdigest()


def load_json(path):
    try:
        d = json.load(open(path))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_json(path, d):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(d, f)
    except OSError:
        pass


def tree_changes(tree):
    """(changed source files, the new ones among them) of one attempt's copy. Tests and config files are left out
    (the grader drops them), and so are new files outside a package."""
    ws = os.path.join(ROOT, tree)
    if not os.path.isdir(os.path.join(ws, ".git")):
        return [], []
    code, out = git_out(["status", "--porcelain", "--untracked-files=all"], ws)
    files, new = [], []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        p = line[3:].strip().strip('"')
        if " -> " in p:
            p = p.split(" -> ")[1]
        if p.startswith(".adk_exec") or "__pycache__" in p or p.endswith(".pyc") or is_protected(p):
            continue
        if line[:2].strip() == "??":
            if not os.path.isfile(os.path.join(ws, os.path.dirname(p), "__init__.py")):
                continue
            new.append(p)
        files.append(p)
    return files, new


def snapshot(tree, files, new):
    """The changed files of one attempt, byte for byte, in /tmp/swe_<tree>/snap: what root_apply copies into
    /workspace. (Until v24f the patch text went through `git apply`; a file with CRLF line ends, with bytes that are
    not UTF-8 or with a non-ASCII name then never reached /workspace: container test 2026-11-26.)"""
    snap = os.path.join(TMP + "/swe_" + tree, "snap")
    ws = os.path.join(ROOT, tree)
    try:
        shutil.rmtree(snap, ignore_errors=True)
        os.makedirs(os.path.join(snap, "files"), exist_ok=True)
        for p in files:
            src, dst = os.path.join(ws, p), os.path.join(snap, "files", p)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        save_json(os.path.join(snap, "snap.json"), {"files": files, "new": new})
    except OSError:
        pass


def tree_patch(tree, changes=None):
    """One attempt's source changes against the original code as patch text ('' = none): for comparing and showing.
    What goes into /workspace is the snapshot of the files, not this text."""
    ws = os.path.join(ROOT, tree)
    files, new = changes if changes is not None else tree_changes(tree)
    if not files:
        return ""
    env = None
    if new:
        idx = os.path.join(TMP + "/swe_" + tree, "index")
        try:
            os.makedirs(os.path.dirname(idx), exist_ok=True)
            shutil.copyfile(os.path.join(ws, ".git", "index"), idx)
            env = dict(os.environ, GIT_INDEX_FILE=idx)
            git_out(["add", "-N", "--"] + new, ws, env)
        except OSError:
            env = None
    code, diff = git_out(["diff", "--binary", "--no-color", "HEAD", "--"] + files, ws, env)
    return diff if code == 0 else ""


def tree_meta(tree):
    """{tree, diff, sha, stage 0-3 (none / changed / tested / tested and reviewed since the last change), timeup}"""
    st, ws = TMP + "/swe_" + tree, os.path.join(ROOT, tree)
    files, new = tree_changes(tree)
    diff = tree_patch(tree, (files, new))
    if not diff.strip():
        files, new = [], []
    snapshot(tree, files, new)
    last = max([os.path.getmtime(os.path.join(ws, f)) for f in files if os.path.exists(os.path.join(ws, f))] or [0])

    def flag(name):
        f = os.path.join(st, name)
        return os.path.exists(f) and os.path.getmtime(f) >= last
    stage = 0
    if diff.strip():
        stage = 1 + int(flag("tested")) + int(flag("tested") and flag("reviewed"))
    return {"tree": tree, "diff": diff, "sha": sha(diff) if diff.strip() else "", "stage": stage, "files": files,
            "timeup": os.path.exists(os.path.join(st, "timeup")), "last": last}


def root_diff_sha():
    code, d = git_out(["diff", "--no-color", "HEAD"], ROOT)
    return sha(d)


def root_tree():
    """/workspace as it is now, as a git tree id (through a scratch index; the copies w1/w2 are excluded)."""
    idx = os.path.join(SHARED, "root_index")
    try:
        os.makedirs(SHARED, exist_ok=True)
        # copy2 keeps the index file's time: git compares a file's content only when its time is not older than the
        # index's ("racy" entries). A plain copy is newer than everything, so a same-size edit written in the same
        # clock tick as the checkout before it looked unchanged (v24c full run, rich_3006: `==` -> `is`; the patch
        # in /workspace was then taken for a misplaced edit and "moving" it undid the attempt's own change)
        shutil.copy2(os.path.join(ROOT, ".git", "index"), idx)
    except OSError:
        return ""
    env = dict(os.environ, GIT_INDEX_FILE=idx)
    git_out(["add", "-A", "--", "."], ROOT, env)
    code, out = git_out(["write-tree"], ROOT, env)
    return out.strip() if code == 0 else ""


def head_tree():
    code, out = git_out(["rev-parse", "HEAD^{tree}"], ROOT)
    return out.strip()


def root_apply(meta):
    """Make /workspace hold exactly this attempt's patch (meta None: the unchanged code). Anything else found there
    (an edit sent without the attempt's folder in its path) is saved under /tmp/swe/strays and removed."""
    s = load_json(ROOT_JSON)
    exp, cur = s.get("root_tree") or head_tree(), root_tree()
    if cur and exp and cur != exp:
        try:
            d = os.path.join(SHARED, "strays")
            os.makedirs(d, exist_ok=True)
            code, text = git_out(["diff", "--no-color", exp, cur], ROOT)
            with open(os.path.join(d, "dropped_%d.diff" % int(time.time())), "w") as f:
                f.write(text)
        except OSError:
            pass
    git_out(["checkout", "-q", "--", "."], ROOT)
    for p in s.get("new", []):
        try:
            os.remove(os.path.join(ROOT, p))
        except OSError:
            pass
    ok, new = True, []
    if meta and meta.get("diff", "").strip():
        path = os.path.join(SHARED, "apply.diff")
        with open(path, "w") as f:
            f.write(meta["diff"])
        snap = os.path.join(TMP + "/swe_" + meta["tree"], "snap")
        info = load_json(os.path.join(snap, "snap.json"))
        new = [p for p in info.get("new", []) if isinstance(p, str)]
        ok = bool(info.get("files"))
        try:
            for f in info.get("files", []):
                src, dst = os.path.join(snap, "files", f), os.path.join(ROOT, f)
                if os.path.isfile(src):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.copy2(src, dst)
                elif os.path.lexists(dst):               # the attempt deleted this file
                    os.remove(dst)
        except OSError:
            ok = False
        if not ok:                                       # never leave half a patch in /workspace
            git_out(["checkout", "-q", "--", "."], ROOT)
            for f in new:
                try:
                    os.remove(os.path.join(ROOT, f))
                except OSError:
                    pass
            new = []
    save_json(ROOT_JSON, {"tree": meta["tree"] if meta and ok else "", "sha": meta["sha"] if meta and ok else "",
                          "new": new if ok else [], "root_tree": root_tree(), "t": time.time()})
    return ok


def locked():
    import fcntl
    os.makedirs(SHARED, exist_ok=True)
    f = open(os.path.join(SHARED, "lock"), "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def last_view(tree, files):
    """When this attempt last viewed one of these files (0 = never)."""
    best = 0
    try:
        for line in open(os.path.join(TMP + "/swe_" + tree, "calls")):
            try:
                t, c, a = json.loads(line)
            except ValueError:
                continue
            if c == "view" and a and any(rel(a[0]) == f or os.path.basename(a[0]) == os.path.basename(f) for f in files):
                best = max(best, t)
    except OSError:
        pass
    return best


def rescue_stray():
    """An edit_file path without the attempt's folder changes /workspace itself. Such an edit (whatever /workspace
    holds beyond the patch put there) is moved into the copy of the attempt that viewed the file last, when that is
    the caller; /workspace goes back to what it held. Returns a note for the agent."""
    if os.path.exists(os.path.join(SHARED, "picked")):
        return ""
    s = load_json(ROOT_JSON)
    exp, cur = s.get("root_tree") or head_tree(), root_tree()
    if not exp or not cur or exp == cur:
        return ""
    code, text = git_out(["diff", "--binary", "--no-color", exp, cur], ROOT)
    if code != 0 or not text.strip():
        return ""
    files = re.findall(r"^diff --git a/(\S+)", text, re.M)
    others_last = max([last_view(t, files) for t in TREES if t != TREE] or [0])
    seen = s.get("stray_seen") or {}
    if last_view(TREE, files) < others_last and time.time() - seen.get(cur, time.time()) < 60:
        if cur not in seen:                         # the other attempt's edit: its next command moves it
            s["stray_seen"] = {cur: time.time()}
            save_json(ROOT_JSON, s)
        return ""
    d = os.path.join(SHARED, "strays")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "%s_%d.diff" % (TREE, int(time.time())))
    with open(path, "w") as f:
        f.write(text)
    mine = last_view(TREE, files) >= others_last
    ok = False
    before = tree_patch(TREE) if mine else ""
    if mine:
        try:
            r = subprocess.run(["git", "apply", "--whitespace=nowarn", path], cwd=WS, capture_output=True, text=True, timeout=60)
            ok = r.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            ok = False
        if ok and before.strip() and not tree_patch(TREE).strip():
            # safety net: a real misplaced edit never removes the caller's whole change. Undo and say nothing.
            subprocess.run(["git", "apply", "-R", "--whitespace=nowarn", path], cwd=WS, capture_output=True, text=True, timeout=60)
            root_apply(None)
            return ""
    held = None
    if s.get("sha"):
        try:
            held = {"tree": s.get("tree", ""), "sha": s["sha"], "diff": open(os.path.join(SHARED, "apply.diff")).read()}
        except OSError:
            held = None
    s["root_tree"] = cur                            # already saved above: root_apply must not save it again
    save_json(ROOT_JSON, s)
    root_apply(held)
    if not mine:
        return ""
    names = ", ".join(PFX + f for f in files[:3])
    if ok:
        return ("(Your last edit_file used a path without %s in front; the change was moved into your copy: %s. "
                "Always write file paths as %sFILE.)\n" % (PFX, names, PFX))
    return ("(Your last edit_file used a path without %s in front, so it did not change your copy. Send it again "
            "with the path %s.)\n" % (PFX, names))


def publish():
    """After a command of attempt TREE: record its patch, and decide whose patch /workspace holds."""
    if not TREE or os.path.exists(os.path.join(SHARED, "picked")):
        return
    lock = locked()
    try:
        me = tree_meta(TREE)
        with open(os.path.join(STATE, "patch.diff"), "w") as f:
            f.write(me["diff"])
        save_json(os.path.join(STATE, "meta.json"), {k: v for k, v in me.items() if k != "diff"})
        s = load_json(ROOT_JSON)
        holder, hsha = s.get("tree", ""), s.get("sha", "")
        if True:
            # /workspace holds the patch of the attempt that is furthest along (ties: the one it holds already), from
            # the first landed edit on: an attempt can loop on edit_file past its time (bench24, rich_3882: to the
            # session limit), and then the harness grades /workspace as it is
            cands = []
            if me["sha"]:
                cands.append((me["stage"], int(holder == TREE), TREE, me["sha"], me["diff"]))
            for other_t in TREES:
                if other_t == TREE:
                    continue
                other = load_json(os.path.join(TMP + "/swe_" + other_t, "meta.json"))
                if other.get("sha"):
                    try:
                        od = open(os.path.join(TMP + "/swe_" + other_t, "patch.diff")).read()
                    except OSError:
                        od = ""
                    if od.strip():
                        cands.append((other.get("stage", 0), int(holder == other_t), other_t, other["sha"], od))
            if cands:
                best = max(cands, key=lambda c: c[:3])
                if best[2] != holder or best[3] != hsha:
                    root_apply({"tree": best[2], "sha": best[3], "diff": best[4]})
            elif hsha:
                root_apply(None)
    finally:
        lock.close()


def patch_key(diff):
    """What a patch changes, without line numbers and context: equal keys = the same fix."""
    key, f = [], ""
    for l in diff.splitlines():
        if l.startswith("diff --git "):
            f = l.split(" b/")[-1]
        elif (l.startswith("+") and not l.startswith("+++")) or (l.startswith("-") and not l.startswith("---")):
            if l[1:].strip():
                key.append((f, l[0], l[1:].strip()))
    return sorted(key)


def shown(diff, limit=110):
    lines = [l for l in diff.splitlines() if not l.startswith(("index ", "diff --git "))]
    return "\n".join(lines[:limit]) + ("\n... (%d more lines)" % (len(lines) - limit) if len(lines) > limit else "")


def session_left():
    try:
        return SESSION - (time.time() - float(open(os.path.join(SHARED, "start")).read()))
    except (OSError, ValueError):
        return None


SUBMIT = "[next: call submit_patch now]"


def cmd_pick(args):
    """pick: the picker's first command (scripts/pick.py runs it). Puts the patch to submit into /workspace when the
    choice is clear, otherwise shows both patches and asks for `choose 1` or `choose 2`."""
    picked = os.path.join(SHARED, "picked")
    if os.path.exists(picked):
        print("The chosen patch is in place in /workspace.")
        print(SUBMIT)
        return
    lock = locked()
    try:
        metas = [tree_meta(t) for t in TREES]
        cands = [m for m in metas if m["sha"]]
        for m in metas:
            try:
                os.makedirs(SHARED, exist_ok=True)
                with open(os.path.join(SHARED, "cand_%s.diff" % m["tree"]), "w") as f:
                    f.write(m["diff"])
            except OSError:
                pass
        save_json(os.path.join(SHARED, "pick.json"), {"t": time.time(), "left": session_left(), "cands": [
            {k: v for k, v in m.items() if k != "diff"} for m in metas]})
        if not cands:
            stray = root_diff_sha() != EMPTY_SHA
            print("Neither attempt left a change in its copy of the repository%s." % (
                "; /workspace holds an edit made outside the copies, which is kept" if stray else ", so there is no patch"))
            open(picked, "w").write("none")
            print(SUBMIT)
            return
        n = lambda m: m["tree"][1:]

        def groups(ms):
            g = collections.OrderedDict()
            for m in ms:
                g.setdefault(tuple(patch_key(m["diff"])), []).append(m)
            return list(g.values())

        def place(m, why, text):
            root_apply(m)
            open(picked, "w").write(m["tree"] + " " + why)
            print(text)
            print(SUBMIT)
        gs = groups(cands)
        if len(gs) == 1:
            place(cands[0], "only" if len(cands) == 1 else "equal",
                  "Only attempt %s changed the code; its patch is in place in /workspace." % n(cands[0]) if len(cands) == 1
                  else "The attempts made the same change; it is in place in /workspace.")
            return
        done = [m for m in cands if m["stage"] == 3 and not m["timeup"]]
        if done and len(done) < len(cands):
            # offline, pairs of runs with one right patch: when only one run ended before the time limit, it was
            # the right one in 100% (30% of such pairs): unfinished attempts are left out
            cands, gs = done, groups(done)
            if len(gs) == 1:
                place(done[0], "finished", "Attempt %s finished, tested and reviewed its patch; the other attempts did "
                      "not finish or made the same change. The finished patch is in place in /workspace." % n(done[0]))
                return
        gs.sort(key=lambda g: -len(g))
        if len(gs[0]) >= 2 and len(gs[0]) > len(gs[1]):
            place(gs[0][0], "majority", "%d attempts made the same change; it is in place in /workspace." % len(gs[0]))
            return
        shown_ms = [g[0] for g in sorted(gs, key=lambda g: g[0]["tree"])]
        default = max(shown_ms, key=lambda m: (m["stage"], -int(m["tree"][1:])))
        root_apply(default)
        left = session_left()
        if left is not None and left < 45:
            open(picked, "w").write(default["tree"] + " notime")
            print("Different patches, and no time left to compare them: patch %s is in place in /workspace." % n(default))
            print(SUBMIT)
            return
        nums = [n(m) for m in shown_ms]
        save_json(os.path.join(SHARED, "shown.json"), {"nums": nums})
        print("The attempts changed the code differently. Exactly one patch can be submitted.")
        for m in shown_ms:
            print("\n=== Patch %s ===" % n(m))
            print(shown(m["diff"], 110 if len(shown_ms) == 2 else 80))
        print("\n[next: decide which patch fixes the issue correctly (compare what each one changes with what the issue "
              "asks for), then run_command with command %s]" % " or ".join("choose " + x for x in nums))
    finally:
        lock.close()


def cmd_choose(args):
    picked = os.path.join(SHARED, "picked")
    word = " ".join(args).lower()
    nums = load_json(os.path.join(SHARED, "shown.json")).get("nums") or [t[1:] for t in TREES]
    usage = " or ".join("choose " + x for x in nums)
    m = re.search(r"\b([1-9])\b", word)
    which = m.group(1) if m else None
    if which not in nums:
        print("Usage: %s." % usage)
        print("[next: run_command with command %s]" % usage)
        return
    try:
        diff = open(os.path.join(SHARED, "cand_w%s.diff" % which)).read()
    except OSError:
        diff = ""
    if not diff.strip():
        print("There is no patch %s. Run choose with the other number." % which)
        return
    lock = locked()
    try:
        ok = root_apply({"tree": "w" + which, "diff": diff, "sha": sha(diff)})
        open(picked, "w").write("w%s chosen" % which)
    finally:
        lock.close()
    print("Patch %s is in place in /workspace%s." % (which, "" if ok else " (it did not apply cleanly)"))
    print(SUBMIT)


def attempt_over():
    """This attempt's time or calls are used up, or it was ended after another attempt finished."""
    if not TREE:
        return False
    if os.path.exists(os.path.join(STATE, "timeup")):
        return True
    left = time_left()
    if left is not None and left < TWIN_STOP:
        return True
    try:
        return int(open(os.path.join(STATE, "allcalls")).read() or 0) >= TWIN_CALLS
    except (OSError, ValueError):
        return False


PICK_COMMANDS = {"pick": cmd_pick, "choose": cmd_choose}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd in PICK_COMMANDS:
        os.chdir(ROOT)
        PICK_COMMANDS[cmd](sys.argv[2:])
        return
    if not TREE:
        if os.path.exists(os.path.join(SHARED, "twins")) and cmd != "grep":     # grep also serves pipelines
            print(NO_TREE)
            return
        run_main()
        return
    sys.argv[2:] = [own_path(a, cmd) for a in sys.argv[2:]]
    if cmd != "resume":
        # every helper command of this attempt counts (also grep and pytest): in the v24c full run one attempt used
        # 72 of the session's 100 tool calls and the picker could not run
        try:
            os.makedirs(STATE, exist_ok=True)
            cf = os.path.join(STATE, "allcalls")
            n_all = int(open(cf).read() or 0) if os.path.exists(cf) else 0
            with open(cf, "w") as f:
                f.write(str(n_all + 1))
        except (OSError, ValueError):
            n_all = 0
        if n_all >= TWIN_CALLS:
            print(CALLS_UP)
            return
    if cmd == "grep":                   # the real grep, with the folder put in front of the file names it prints
        real = "/usr/bin/grep" if os.path.exists("/usr/bin/grep") else "/bin/grep"
        r = subprocess.run([real] + sys.argv[2:], capture_output=True, text=True, errors="replace")
        sys.stdout.write(twin_text(r.stdout, "grep"))
        sys.stderr.write(r.stderr)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(r.returncode)
    note = ""
    try:
        lock = locked()
        try:
            note = rescue_stray()
        finally:
            lock.close()
    except Exception:
        pass
    real_out, buf = sys.stdout, io.StringIO()
    sys.stdout = buf
    try:
        if note:
            print(RAW0 + note.rstrip("\n") + RAW1)
        run_main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code if isinstance(e.code, str) else "failed")
    except Exception as exc:
        print("%s failed (%s: %s)." % (cmd or "swe", type(exc).__name__, str(exc)[:200]))
    finally:
        sys.stdout = real_out
        try:
            real_out.write(twin_text(buf.getvalue(), cmd))
        except Exception:
            real_out.write(buf.getvalue().replace("\x01", "").replace("\x02", ""))
        real_out.flush()
    try:
        publish()
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code if isinstance(e.code, str) else "failed")
    except Exception as exc:  # never crash: always give the model a usable answer
        print("%s failed (%s: %s)." % (sys.argv[1] if len(sys.argv) > 1 else "swe", type(exc).__name__, str(exc)[:200]))
