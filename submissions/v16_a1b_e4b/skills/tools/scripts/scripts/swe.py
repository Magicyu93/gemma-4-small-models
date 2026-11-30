"""v16 agent-computer interface: one file, installed by setup.py as shell commands in /usr/local/bin.

Commands (argv[1] picks one): search, view, edit, insert, undo.
Design (docs/v16_plan.md, guide principle 3): bounded output, line numbers everywhere, edits by line range with a
syntax check that undoes a broken edit, warnings for the usual off-by-one slips. Never crashes: every failure
prints a usable message. Writes only the file being edited and its backups under /tmp/swe.
"""
import ast
import collections
import math
import os
import re
import shutil
import sys
import time

WS = "/workspace"
STATE = "/tmp/swe"
MAX_VIEW = 100          # lines per view
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "build", "dist", ".tox", "site-packages"}
STOP = set("the a an and or of to in is it be for on with as by this that not are was from at if when use using "
           "should can we i you but have has do does get set new add fix bug issue error self none true false "
           "return import def class python file code value values which will would there their into also than "
           "then just like only more some any all one two may make makes".split())


# ----------------------------------------------------------------------------------------------- helpers
def rel(path):
    p = path.strip()
    if p.startswith(WS + "/"):
        p = p[len(WS) + 1:]
    while p.startswith("./"):
        p = p[2:]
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
    best = [p for p in sorted(score, key=lambda p: -score[p]) if score[p] > 0][:5]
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
            print("  ... %d more matching lines" % (len(hits) - 5))
    print("\nNext: view the most relevant function by its line range.")


# ----------------------------------------------------------------------------------------------- view
def cmd_view(args):
    """view FILE [START [END]]: numbered lines (at most 100). A long file without a range gives its outline."""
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
    print("%s lines %d-%d of %d" % (path, start, end, n))
    print(numbered(lines[start - 1:end], start))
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
            print(numbered(out[lo - 1:hi], lo))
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
    print(numbered(out[lo - 1:hi], lo))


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
              "edit %s %d %d <<'EOF', then the lines, then EOF on its own line. "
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


COMMANDS = {"search": cmd_search, "view": cmd_view, "edit": cmd_edit, "insert": cmd_insert, "undo": cmd_undo}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("Commands: " + ", ".join(COMMANDS))
        return
    os.chdir(WS)
    COMMANDS[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (None, 0):
            print(e.code if isinstance(e.code, str) else "failed")
    except Exception as exc:  # never crash: always give the model a usable answer
        print("%s failed (%s: %s)." % (sys.argv[1] if len(sys.argv) > 1 else "swe", type(exc).__name__, str(exc)[:200]))
