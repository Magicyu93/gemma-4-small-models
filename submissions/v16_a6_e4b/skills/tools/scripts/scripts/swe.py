"""v16 agent-computer interface: one file, installed by setup.py as shell commands in /usr/local/bin.

Commands (argv[1] picks one): search, view, edit, insert, undo, tests, review, probe.
A3 adds a time/stage line after every command and a notice for repeated view/search calls.
A5 (2026-11-22, docs/signal_plan.md): honest test signals. A new failure is rerun once on the patched code before it
is reported (flaky tests dropped); the traceback shown is the new failure's own; PASS says the existing tests do not
show the issue is fixed; a run with 0 tests does not count as tested; review shows the last verification.
A6 (2026-11-23, docs/edit_plan.md): edits by line range replace edit_file (A5: 77% of edit_file calls failed,
452/658 failures were re-sends of a failed edit; copy slips like [:2] -> [0:2]). view numbers its lines again;
edit with no heredoc prints a ready template of the current lines; NNN| prefixes copied into the new text are
stripped; an identical repeated edit is refused; a template sent back unchanged is a no-op.
probe (P1): runs /tmp/probe.py on the original code and, once there are edits, on the patched code, and says
whether the output changed and whether the changed functions ran. setup.py's CONFIG picks commands and budget.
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
    return "\n".join("%5d| %s" % (start + i, l) for i, l in enumerate(lines))


NUM_PREFIX = re.compile(r"^ *\d+\| ?")


def strip_numbers(lines):
    """Remove 'NNN| ' prefixes when every non-empty line has one (copied from view output)."""
    body = [l for l in lines if l.strip()]
    if body and all(NUM_PREFIX.match(l) for l in body):
        return [NUM_PREFIX.sub("", l, count=1) for l in lines], True
    return lines, False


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
    print("%s lines %d-%d of %d (the numbers before | are line numbers, not part of the file):" % (path, start, end, n))
    print(numbered(lines[start - 1:end], start))
    try:
        with open(os.path.join(STATE, "last_view"), "w") as f:
            f.write("%s %d %d" % (path, start, end))
    except OSError:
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


def range_args(args):
    """Accept FILE START END, FILE START-END, FILE:START-END and FILE START,END."""
    if not args:
        return args
    m = re.match(r"^(.+?):(\d+)(?:[-:,](\d+))?$", args[0])
    if m and not os.path.exists(os.path.join(WS, rel(args[0]))):
        args = [m.group(1), m.group(2)] + ([m.group(3)] if m.group(3) else []) + args[1:]
    if len(args) >= 2:
        m = re.match(r"^(\d+)[-:,](\d+)$", args[1])
        if m:
            args = [args[0], m.group(1), m.group(2)] + args[2:]
    return args


def template(cmd, path, start, end, cur):
    """A ready-to-edit command holding the current lines (the model edits text it can see, not text it recalls)."""
    body = cur[start - 1:end] if end >= start else []
    print("Copy this whole command into one run_command call, change the lines between <<'EOF' and EOF to the new "
          "code (keep the indentation), and run it:")
    print("%s %s %d %d <<'EOF'" % (cmd, path, start, end) if cmd == "edit" else "%s %s %d <<'EOF'" % (cmd, path, start))
    print("\n".join(body) if body else "<new lines here>")
    print("EOF")


def edit_key(path, args, data):
    import hashlib
    return "edit %s %s %s" % (file_sig(path), " ".join(args),
                              hashlib.md5((data or "").encode("utf8", "replace")).hexdigest())


def edit_seen(path, args, data):
    """Loop guard: this edit was already applied and the file has not changed since (the key is stored with the
    file state AFTER the edit, so an identical re-send matches)."""
    try:
        return edit_key(path, args, data) in set(open(os.path.join(STATE, "seen")).read().split("\n"))
    except OSError:
        return False


def edit_done(path, args, data):
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(os.path.join(STATE, "seen"), "a") as f:
            f.write(edit_key(path, args, data) + "\n")
    except OSError:
        pass


def no_edit_hint():
    """tests/review/pytest before any edit (A6 smoke: rich_3486 ran review 19 times with an empty patch)."""
    print("You have not edited any file yet, so there is nothing to test or review. Make the fix first with edit "
          "(one run_command call with the new lines in a heredoc):")
    try:
        path, a, b = open(os.path.join(STATE, "last_view")).read().split()
        a, b = int(a), int(b)
    except (OSError, ValueError):
        print("edit FILE START END <<'EOF'\n<the new lines>\nEOF")
        return
    print("edit %s START END <<'EOF'\n<the new lines>\nEOF" % path)
    print("with START and END = the lines to replace, from your view of %s %d-%d." % (path, a, b))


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
            if end >= start:
                print("Lines %d-%d of %s are still:" % (start, end, path))
                print(numbered(old[start - 1:end], start))
            print("Fix the replacement text (indentation, brackets, quotes), or pick START END so that whole "
                  "statements are replaced, and run the edit again.")
            return False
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
    if end >= start and end - start < 8:
        print("Replaced:")
        print("\n".join("    - " + l for l in old[start - 1:end]))
    lo = max(1, start - 3)
    hi = min(len(out), start + len(new_lines) + 2)
    print("Now:")
    print(numbered(out[lo - 1:hi], lo))
    return True


def cmd_edit(args):
    """edit FILE START END, new text from a heredoc: replaces lines START-END (inclusive).
    edit FILE START END --delete removes them."""
    args = range_args(args)
    if len(args) < 3:
        print("Usage: edit FILE START END <<'EOF' ... EOF (see view for the line numbers).")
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
    if start > end:
        start, end = end, start
    if not (1 <= start <= end <= n):
        print("Lines %d-%d are not inside %s (1-%d). For new lines use insert FILE LINE." % (start, end, path, n))
        return
    if "--delete" in args:
        if edit_seen(path, args, "--delete"):
            print("You already ran exactly this delete. Lines around %d now:" % start)
            print(numbered(old[max(0, start - 3):min(n, start + 3)], max(1, start - 2)))
            return
        if apply_lines(path, old, start, end, [], "Edited"):
            edit_done(path, args, "--delete")
        return
    data = read_stdin() or text_from_args(args[3:])
    if data is None or data == "":
        print("No new text received: the heredoc with the new lines must come right after the command, in the same "
              "run_command call.")
        template("edit", path, start, end, old)
        print("To remove the lines instead: edit %s %d %d --delete" % (path, start, end))
        return
    new_lines, stripped = strip_numbers(data.split("\n"))
    if stripped:
        print("(Removed the NNN| line-number prefixes from your new lines: they are not part of the file.)")
    if edit_seen(path, args, "\n".join(new_lines)):
        print("You already ran exactly this edit and it was applied; running it again would apply it twice. "
              "Lines %d-%d now:" % (max(1, start - 2), min(n, end + 2)))
        print(numbered(old[max(0, start - 3):min(n, end + 2)], max(1, start - 2)))
        return
    if new_lines == old[start - 1:end]:
        print("No change: your new lines are the same as lines %d-%d now. Change the text between <<'EOF' and EOF "
              "to the fixed code." % (start, end))
        return
    if apply_lines(path, old, start, end, new_lines, "Edited"):
        edit_done(path, args, "\n".join(new_lines))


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
        print("No new text received: the heredoc with the new lines must come right after the command, in the same "
              "run_command call. The lines go before line %d:" % line)
        print(numbered(old[max(0, line - 3):min(n, line + 1)], max(1, line - 2)))
        template("insert", path, line, line - 1, old)
        return
    new_lines, stripped = strip_numbers(data.split("\n"))
    if stripped:
        print("(Removed the NNN| line-number prefixes from your new lines: they are not part of the file.)")
    if edit_seen(path, ["insert"] + args[:2], "\n".join(new_lines)):
        print("You already inserted exactly these lines here; running it again would insert them twice. "
              "Lines around %d now:" % line)
        print(numbered(old[max(0, line - 3):min(n, line + len(new_lines) + 2)], max(1, line - 2)))
        return
    if apply_lines(path, old, line, line - 1, new_lines, "Inserted into"):
        edit_done(path, ["insert"] + args[:2], "\n".join(new_lines))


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


def config():
    """{"minutes": 8, "mode": "fix" | "probe"} written by setup.py next to this file."""
    try:
        import json
        return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")))
    except Exception:
        return {"minutes": 8, "mode": "fix"}


TOTAL = int(config().get("minutes", 8)) * 60
MODE = config().get("mode", "fix")


def time_left():
    try:
        start = float(open(os.path.join(STATE, "start")).read())
    except (OSError, ValueError):
        return None
    return TOTAL - (time.time() - start)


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


def run_pytest(targets, cwd, timeout):
    cmd = ["python3", "-s", "-m", "pytest", "-q", "-rf", "--tb=short", "--no-header", "-p", "no:cacheprovider",
           "--import-mode=prepend"] + (["--timeout=10"] if has_timeout_plugin() else []) + targets
    return sh(cmd, cwd=cwd, timeout=timeout, env=PYTEST_ENV)


def ran_tests(out):
    """True when pytest ran at least one test (a summary with passed/failed/error counts)."""
    return bool(re.search(r"\b\d+ (passed|failed|error)", out))


def note_tests(summary, verdict):
    """Remember the last real test run for review and the stage line (flag 'tested')."""
    try:
        with open(os.path.join(STATE, "last_tests"), "w") as f:
            f.write("%s (%s)" % (summary, verdict))
        open(os.path.join(STATE, "tested"), "w").close()
    except OSError:
        pass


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
            no_edit_hint()
            return
        targets = pick_tests(srcs)
        if not targets:
            print("Found no existing test file that uses %s. Run the issue's example with python3 instead, "
                  "or give a test file: tests TEST_FILE." % ", ".join(srcs))
            return
        print("Test files for %s: %s" % (", ".join(srcs), " ".join(targets)))
    code, out = run_pytest(targets, WS, budget)
    summ = summary_line(out)
    if code == 124:
        print("Tests timed out after %d s. Run a single test file or test id instead." % budget)
        return
    failed = parse_failed(out)
    if code == 0:
        print("PASSED: %s" % (summ or "all tests passed"))
        print("These tests existed before the issue and pass on the original code too: they show your change broke "
              "nothing they check, not that the issue is fixed.")
        if ran_tests(out):
            note_tests(summ, "passed")
        return
    if code in (4, 5) or (not failed and code != 1):
        tail = "\n".join(out.strip().splitlines()[-15:])
        print("pytest could not run these tests (exit %d):\n%s" % (code, tail))
        return
    print("Result: %s" % summ)
    new, old = failed, []
    left = time_left()
    if failed and (left is None or left > 60) and make_base():
        ids = [f for f in failed if "::" in f][:20] or failed[:20]
        bcode, bout = run_pytest(ids, BASE, min(90, budget))
        bfailed = set(parse_failed(bout))
        if bcode not in (124, 4, 5):
            old = [f for f in failed if f in bfailed]
            new = [f for f in failed if f not in bfailed]
    flaky = []
    if new and (time_left() is None or time_left() > 60):
        # rerun the new failures once on the patched code: offline/timing tests fail at random (signal bench:
        # requests TestTimeout::test_encoded_methods showed up as a NEW FAILURE on 8/13 gold patches)
        rcode, rout = run_pytest(new[:20], WS, min(60, budget))
        if rcode not in (124, 4, 5):
            again = set(parse_failed(rout))
            flaky = [f for f in new if f not in again]
            new = [f for f in new if f in again]
    if new:
        print("NEW FAILURES (they pass on the original code): your change broke them, or they check the old "
              "behaviour that the issue asks to change. Read the failure: fix your code unless the issue asks for "
              "exactly this change.")
        for f in new[:10]:
            print("  " + f)
    if flaky:
        print("Failed once but passed when rerun (flaky, not caused by you): %s" % ", ".join(flaky[:6]))
    if old:
        print("Already failing on the original code (not caused by you): %s" % ", ".join(old[:6]))
    if new:
        # the first new failure's own short traceback
        blocks = re.split(r"\n_{3,} (.+?) _{3,}\n", out)
        names = [f.split("::")[-1] for f in new]
        for i in range(1, len(blocks) - 1, 2):
            head = blocks[i].split("[")[0].split(".")[-1]
            if any(head == n.split("[")[0] for n in names):
                body = []
                for l in blocks[i + 1].strip().splitlines():
                    if l.startswith("====") or l.startswith("---------"):
                        break
                    body.append(l)
                print("\nFirst new failure (%s):" % blocks[i])
                print("\n".join(body[-25:]))
                break
    else:
        print("No new failures. The tests that pass existed before the issue: they do not show it is fixed.")
    if ran_tests(out):
        note_tests(summ, "%d new failures" % len(new) if new else "no new failures")


# ----------------------------------------------------------------------------------------------- review
def cmd_review(args):
    """review: your patch as the grader will take it, with red flags."""
    files = changed_files()
    if not files:
        no_edit_hint()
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
    last_change = max([os.path.getmtime(os.path.join(WS, p)) for st, p in files
                       if os.path.exists(os.path.join(WS, p))] or [0])
    lt = os.path.join(STATE, "last_tests")
    if os.path.exists(lt) and os.path.getmtime(lt) >= last_change:
        print("\nLast test run after your last change: %s" % open(lt).read().strip())
    else:
        print("\nNo test run since your last change.")
    lp = os.path.join(STATE, "last_probe")
    if os.path.exists(lp) and os.path.getmtime(lp) >= last_change:
        print("Last probe after your last change: %s" % open(lp).read().strip())
    if not flags:
        print("No flags (the flags only check the patch's form, not whether it fixes the issue).")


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
    code, out = sh(cmd + args, cwd=WS, timeout=budget, env=PYTEST_ENV)
    lines = out.rstrip().splitlines()
    if len(lines) > 80:
        print("... (%d lines cut)" % (len(lines) - 80))
    print("\n".join(lines[-80:]))
    if code == 124:
        print("Timed out after %d s: run fewer tests." % budget)
    if ran_tests(out):
        note_tests(summary_line(out), "pytest exit %d" % code)
    else:
        print("0 tests ran, so this does not count as testing. Run tests with no arguments: it finds the existing "
              "tests related to your change.")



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

# ----------------------------------------------------------------------------------------------- probe
PROBE = "/tmp/probe.py"
PROBE_TIMEOUT = 30
PROBE_WRAPPER = r"""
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
    info["exc"] = {"type": type(e).__name__, "msg": str(e)[:300],
                   "in_script": bool(last is not None and last.filename == script),
                   "script_line": mine[-1].lineno if mine else 0,
                   "where": (last.filename[len(pref):] + ":" + last.name) if last is not None and last.filename.startswith(pref) else ""}
    shown = [f for f in frames if "runpy" not in f.filename and f.filename != "<string>" and not f.filename.endswith("_probe_wrapper.py")]
    sys.stderr.write("Traceback (most recent call last):\n" + "".join(traceback.format_list(shown[-6:]))
                     + "".join(traceback.format_exception_only(type(e), e)))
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


def probe_run(copy):
    """Run PROBE against the code in copy (its own package first on sys.path). {rc, out, exc, calls}"""
    import json
    wrap, outp = "/tmp/swe/_probe_wrapper.py", "/tmp/swe/_probe_out.json"
    with open(wrap, "w") as f:
        f.write(PROBE_WRAPPER)
    try:
        os.remove(outp)
    except OSError:
        pass
    paths = [os.path.join(copy, "src")] if os.path.isdir(os.path.join(copy, "src")) else []
    env = dict(os.environ, PYTHONPATH=":".join(paths + [copy]), PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1",
               PYTHONDONTWRITEBYTECODE="1", COLUMNS="80", TERM="dumb")
    code, out = sh(["timeout", str(PROBE_TIMEOUT), "python3", "-s", wrap, copy, PROBE, outp], cwd=copy,
                   timeout=PROBE_TIMEOUT + 10, env=env)
    try:
        data = json.load(open(outp))
    except (OSError, ValueError):
        data = {}
    calls = [c for c in data.get("calls", []) if not is_test(c[0])]
    return {"rc": code, "out": normalize_out(out, copy), "exc": data.get("exc"), "calls": calls,
            "entries": [e for e in data.get("entries", []) if not is_test(e[0])], "timeout": code in (124, -9, 137)}


def normalize_out(text, copy):
    t = text.replace(copy.rstrip("/") + "/", "").replace(copy, "")
    t = re.sub(r"0x[0-9a-fA-F]{4,}", "0x?", t)
    t = re.sub(r"\b\d+\.\d+ ?(s|ms|seconds)\b", "?s", t)
    return t.strip()


def changed_functions():
    """{(path, qualname)} of the functions/classes around the changed lines of changed source files
    ('<module>' for module-level lines)."""
    out = set()
    for st, p in changed_files():
        if not p.endswith(".py") or is_protected(p):
            continue
        code, diff = sh(["git", "diff", "-U0", "--no-color", "HEAD", "--", p])
        lines = set()
        for m in re.finditer(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff, re.M):
            a, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            lines.update(range(a, a + max(n, 1)))
        if not diff.strip():
            out.add((p, "<module>"))
            continue
        defs = defs_of(p)
        for ln in lines:
            e = enclosing(defs, ln)
            out.add((p, e[2].split(" ", 1)[1] if e else "<module>"))
    return out


def ran_names(calls):
    return {(c[0], c[1].replace(".<locals>", "")) for c in calls}


def show_run(r, title):
    print("=== %s: exit %s%s" % (title, "timeout" if r["timeout"] else r["rc"],
                               "" if not r["exc"] else ", %s raised" % r["exc"]["type"]))
    lines = r["out"].splitlines()
    if len(lines) > 20:
        print("... (%d lines cut)" % (len(lines) - 20))
    print("\n".join(l[:200] for l in lines[-20:]) if lines else "(no output)")


def cmd_probe(args):
    """probe: run /tmp/probe.py on the original code (and on your changed code once you have edits) and compare."""
    if not os.path.isfile(PROBE):
        if seen_before("probe-missing"):
            print("STOP: /tmp/probe.py still does not exist, so probe has nothing to run. probe does not write it. Your "
                  "next call must write it: run_command with cat > /tmp/probe.py <<'EOF' then the script lines, then EOF.")
        else:
            print("No %s yet. Write it with run_command and a heredoc (cat > %s <<'EOF' ... EOF): import the package, "
                  "run the scenario the issue describes through its normal entry points, and print the values the "
                  "issue is about (print('OBSERVED:', value))." % (PROBE, PROBE))
        return
    src_sig = " ".join(file_sig(p) for st, p in changed_files() if not is_protected(p))
    if seen_before("probe %s %s" % (file_sig(PROBE), src_sig)):
        print("You already ran probe on exactly this /tmp/probe.py and this code; the result is in your history above. "
              "Change the script (or the code) before running probe again.")
        return
    if not make_base():
        print("Could not make a copy of the original code; probe runs on your working copy only.")
        show_run(probe_run(WS), "probe on your working copy")
        return
    base = probe_run(BASE)
    show_run(base, "probe on the ORIGINAL code")
    exc = base["exc"] or {}
    notes = []
    if base["timeout"]:
        notes.append("the probe timed out after %d s: make it smaller." % PROBE_TIMEOUT)
    elif exc.get("in_script") and exc.get("type") in ("SyntaxError", "IndentationError", "NameError", "ImportError",
                                                       "ModuleNotFoundError", "AttributeError", "TypeError"):
        notes.append("SCRIPT ERROR: %s at probe line %s is a mistake in the probe itself, not the issue: fix the "
                     "script." % (exc.get("type"), exc.get("script_line")))
    if not base["calls"]:
        notes.append("the probe ran no repository code: import the package and call the code the issue is about.")
    elif not base["out"].strip():
        notes.append("the probe printed nothing: print the values the issue is about.")
    if base["calls"]:
        ent = [(f, q) for f, q in base["entries"] if q != "<module>"]
        print("It ran %d repository functions%s" % (
            len(base["calls"]), "; your script called these directly: " + "; ".join(
                "%s %s" % (f, q) for f, q in ent[:8]) if ent else " (none called directly from your script)"))
    src_changed = [p for st, p in changed_files() if not is_protected(p)]
    verdict = "ran on the original code only"
    if src_changed:
        mine = probe_run(WS)
        show_run(mine, "probe WITH YOUR CHANGE")
        ch = changed_functions()
        hit = sorted(q for p, q in ch if (p, q) in ran_names(mine["calls"]) or q == "<module>")
        same = (base["rc"] == mine["rc"] and base["out"] == mine["out"])
        if same and hit:
            verdict = "OUTPUT UNCHANGED although your changed code ran (%s)" % ", ".join(hit[:4])
            print("VERDICT: %s. Your change does not change what this scenario shows: the cause is probably "
                  "elsewhere (look at the callers and helpers of the code the probe ran), or the probe does not "
                  "show the issue." % verdict)
        elif same:
            verdict = "OUTPUT UNCHANGED and your changed functions did not run"
            print("VERDICT: %s (%s). The probe does not exercise your change: make it call the code you changed, or "
                  "check whether you changed the right place." % (verdict, ", ".join(sorted(q for p, q in ch)[:4])))
        else:
            verdict = "OUTPUT CHANGED"
            import difflib
            d = list(difflib.unified_diff(base["out"].splitlines(), mine["out"].splitlines(), "original", "changed",
                                          lineterm="", n=1))
            print("VERDICT: OUTPUT CHANGED (exit %s -> %s). Check that the new output is exactly what the issue "
                  "asks for:" % (base["rc"], mine["rc"]))
            print("\n".join(l[:200] for l in d[2:32]))
    for n in notes:
        print("NOTE: " + n)
    try:
        with open(os.path.join(STATE, "last_probe"), "w") as f:
            f.write(verdict)
    except OSError:
        pass


COMMANDS = {"search": cmd_search, "view": cmd_view, "edit": cmd_edit, "insert": cmd_insert, "undo": cmd_undo,
            "tests": cmd_tests, "review": cmd_review, "pytest": cmd_pytest, "grep": cmd_grep, "probe": cmd_probe}


def file_sig(path):
    try:
        st = os.stat(os.path.join(WS, path))
        return "%d:%d" % (st.st_mtime_ns, st.st_size)
    except OSError:
        return "-"


def seen_before(key):
    """True when the same call with the same file state was answered before (loop guard, guide P4)."""
    p = os.path.join(STATE, "seen")
    try:
        seen = set(open(p).read().split("\n"))
    except OSError:
        seen = set()
    if key in seen:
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
        if path and seen_before("view %s %s" % (" ".join(args), file_sig(path))):
            print("You already viewed exactly this, and %s has not changed since: the lines are in your history "
                  "above. Use them, or view a different range." % path)
            return True
    if cmd == "search" and args:
        if seen_before("search " + " ".join(sorted(args))):
            print("You already ran this search; its result is in your history above. Search other words, "
                  "or view a function it listed.")
            return True
    return False


CUR = ""


def status_line():
    left = time_left()
    if left is None:
        return
    used = TOTAL - left
    if MODE == "probe":
        if left < 45:
            hint = "time is almost up: reply DONE now"
        elif not os.path.isfile(PROBE):
            hint = "write /tmp/probe.py now, then run probe" if used >= 100 else "find the code"
        elif not os.path.exists(os.path.join(STATE, "last_probe")):
            hint = "run probe"
        else:
            hint = ("if the probe runs the code the issue is about and prints the values the issue is about, reply "
                    "DONE; otherwise improve it and run probe again")
        print("[%dm%02ds of %dm used; %s]" % (used // 60, used % 60, TOTAL // 60, hint))
        return
    src_changed = any(not is_protected(p) for st, p in changed_files())
    last_change = max([os.path.getmtime(os.path.join(WS, p)) for st, p in changed_files()
                       if os.path.exists(os.path.join(WS, p))] or [0])

    def flag(name):
        f = os.path.join(STATE, name)
        return os.path.exists(f) and os.path.getmtime(f) >= last_change
    tested = flag("tested")
    reviewed = flag("reviewed")
    if left < 90:
        hint = "time is almost up: call submit_patch now"
    elif not src_changed and CUR in ("tests", "review", "pytest"):
        hint = "no edit yet: run edit FILE START END <<'EOF' now"
    elif not src_changed and used >= 240:
        hint = "no edit yet: make the fix now"
    elif src_changed and not tested:
        hint = "next: tests"
    elif src_changed and tested and not reviewed:
        hint = "next: review, then submit_patch"
    elif src_changed and reviewed:
        hint = "if the flags are fixed, call submit_patch"
    else:
        hint = "find the code"
    print("[%dm%02ds of %dm used; %s]" % (used // 60, used % 60, TOTAL // 60, hint))


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("Commands: " + ", ".join(COMMANDS))
        return
    global CUR
    cmd, args = sys.argv[1], sys.argv[2:]
    CUR = cmd
    if cmd == "grep":
        cmd_grep(args)
        return
    os.chdir(WS)
    try:
        if not repeat_guard(cmd, args):
            COMMANDS[cmd](args)
            if cmd == "review":     # 'tested' is set by note_tests only when tests really ran (A5)
                open(os.path.join(STATE, "reviewed"), "w").close()
            if cmd in ("edit", "insert", "undo"):
                for f in ("tested", "reviewed"):
                    try:
                        os.remove(os.path.join(STATE, f))
                    except OSError:
                        pass
    finally:
        try:
            sys.stdout.flush()
            status_line()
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
