"""Forgiving search-and-replace for /workspace files (skill script).

Usage (from the agent):
  run_skill_script(skill_name="edit", file_path="scripts/edit.py",
                   args={"file": "pkg/mod.py", "old": "<lines>", "new": "<lines>"})

Matching tiers: exact text, escape-repaired text, trailing-whitespace and
indentation-insensitive lines, then a close fuzzy match of whole lines.
A Python edit that would not compile is refused and the file is left as it was.
"""
import difflib
import os
import re
import sys
import warnings

ROOT = "/workspace"
LOG = "/tmp/.swe_edit_failed"
MIN_LINE = 0.88
MIN_AVG = 0.92
CTX = 2
SHOW_MAX = 30

ALIASES = {
    "file": "file", "filepath": "file", "path": "file", "filename": "file",
    "old": "old", "old_string": "old", "search": "old", "find": "old",
    "new": "new", "new_string": "new", "replace": "new", "replacement": "new",
}


def parse_args(argv):
    vals = {}
    i = 0
    positional = []
    while i < len(argv):
        tok = argv[i]
        key = tok.lstrip("-")
        if tok.startswith("-") and key in ALIASES and i + 1 < len(argv):
            vals[ALIASES[key]] = argv[i + 1]
            i += 2
            continue
        if tok == "--":
            i += 1
            continue
        positional.append(tok)
        i += 1
    for name, v in zip(["file", "old", "new"], positional):
        vals.setdefault(name, v)
    return vals


def numbered(lines, start, end):
    """Lines start..end (0-based, inclusive) with 1-based line numbers."""
    start = max(0, start)
    end = min(len(lines) - 1, end)
    if end - start + 1 > SHOW_MAX:
        end = start + SHOW_MAX - 1
    return "\n".join(f"{n + 1:>5}| {lines[n]}" for n in range(start, end + 1))


NUM_PREFIX = re.compile(r"^\s*\d+\s*[|:]\s?")


def transform(tag, text):
    if "nonum" in tag:
        lines = text.split("\n")
        if all(NUM_PREFIX.match(l) or not l.strip() for l in lines):
            text = "\n".join(NUM_PREFIX.sub("", l, count=1) for l in lines)
    if "n" in tag.split("+") and "\n" not in text:
        text = text.replace("\\n", "\n")
    if "q" in tag.split("+"):
        text = text.replace('\\"', '"')
    if tag == "json":
        text = re.sub(r'\\(["\\\\/nt])', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), text)
    return text


TAGS = ["raw", "n", "q", "n+q", "json", "nonum", "nonum+n", "nonum+q"]


def variants(text):
    """(tag, text) for the text as given plus common copy mistakes repaired."""
    out, seen = [], set()
    for tag in TAGS:
        t = transform(tag, text) if tag != "raw" else text
        if t not in seen:
            seen.add(t)
            out.append((tag, t))
    return out


def strip_blank_edges(lines):
    while lines and not lines[0].strip():
        lines = lines[1:]
    while lines and not lines[-1].strip():
        lines = lines[:-1]
    return lines


def indent_of(s):
    return len(s) - len(s.lstrip(" \t"))


def line_match(src_lines, old_lines):
    """Best window of src matching old line by line.

    Returns (score, start, per_line_ratios, second_best_score)."""
    n = len(old_lines)
    keys = [l.strip() for l in old_lines]
    skeys = [l.strip() for l in src_lines]
    best = (0.0, -1, [])
    second = 0.0
    anchor = max(range(n), key=lambda j: len(keys[j]))
    for i in range(0, len(src_lines) - n + 1):
        # cheap prefilter on the longest line
        a = skeys[i + anchor]
        if keys[anchor] and a != keys[anchor]:
            q = difflib.SequenceMatcher(None, keys[anchor], a)
            if q.real_quick_ratio() < MIN_LINE or q.quick_ratio() < MIN_LINE:
                continue
        ratios = []
        for j in range(n):
            k, s = keys[j], skeys[i + j]
            if k == s:
                ratios.append(1.0)
            elif not k or not s:
                ratios.append(0.0)
            else:
                ratios.append(difflib.SequenceMatcher(None, k, s).ratio())
        score = sum(ratios) / n
        if score > best[0]:
            second = max(second, best[0])
            best = (score, i, ratios)
        elif score > second:
            second = score
    return best[0], best[1], best[2], second


def reindent(new_lines, delta, ch=" "):
    if delta == 0:
        return new_lines
    out = []
    for l in new_lines:
        if not l.strip():
            out.append("")
        elif delta > 0:
            out.append(ch * delta + l)
        else:
            cut = min(-delta, indent_of(l))
            out.append(l[cut:])
    return out


def compile_error(path, text):
    if not path.endswith(".py"):
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, path, "exec")
        return None
    except (SyntaxError, ValueError, UnicodeError) as e:
        if not isinstance(e, SyntaxError):
            return None
        return e


def closest_region(src_lines, old_lines):
    """Index of the source line that best matches the old text."""
    keys = [l.strip() for l in old_lines if l.strip()]
    if not keys:
        return None
    key = max(keys, key=len)
    best = (0.0, None)
    for i, s in enumerate(src_lines):
        if not s.strip():
            continue
        r = difflib.SequenceMatcher(None, key, s.strip()).ratio()
        if r > best[0]:
            best = (r, i)
    if best[0] < 0.5:
        return None
    off = [l.strip() for l in old_lines].index(key)
    return max(0, best[1] - off)


def find_applied(src_lines, old, new):
    """Line index where new already sits as whole lines (and old does not), else None."""
    nl = [l.strip() for l in strip_blank_edges(new.split("\n"))]
    ol = {l.strip() for l in old.split("\n")}
    if sum(1 for l in nl if l) < 2 or all(l in ol for l in nl):
        return None
    skeys = [l.strip() for l in src_lines]
    hits = [i for i in range(len(skeys) - len(nl) + 1) if skeys[i:i + len(nl)] == nl]
    return hits[0] if len(hits) == 1 else None


def already_failed(sig):
    try:
        with open(LOG) as f:
            return sig in f.read().split("\0")
    except OSError:
        return False


def remember_failure(sig):
    try:
        with open(LOG, "a") as f:
            f.write(sig + "\0")
    except OSError:
        pass


def main():
    a = parse_args(sys.argv[1:])
    missing = [k for k in ("file", "old", "new") if k not in a]
    if missing:
        print("EDIT NOT APPLIED: missing " + ", ".join(missing) + ".")
        print('Call run_skill_script(skill_name="edit", file_path="scripts/edit.py", '
              'args={"file": "pkg/mod.py", "old": "<exact lines>", "new": "<new lines>"}).')
        return
    rel, old, new = a["file"], a["old"], a["new"]
    rel = rel[len(ROOT) + 1:] if rel.startswith(ROOT + "/") else rel
    path = os.path.join(ROOT, rel)
    if not os.path.isfile(path):
        print(f"EDIT NOT APPLIED: {rel} does not exist. Use a path relative to /workspace, "
              "for example rich/text.py. To create a new file use write_file.")
        return
    if os.path.basename(path).startswith("test_") or "/tests/" in "/" + rel:
        print("EDIT NOT APPLIED: never edit test files. Fix the source code instead.")
        return
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        src = f.read()
    crlf = "\r\n" in src
    if crlf:
        src = src.replace("\r\n", "\n")
    old = old.replace("\r\n", "\n")
    new = new.replace("\r\n", "\n")
    src_lines = src.split("\n")
    sig = rel + "\x01" + old + "\x01" + new
    if old.strip() == "":
        print("EDIT NOT APPLIED: old is empty. Put 2-5 existing lines in old and repeat them in new "
              "together with the added lines.")
        return

    result = None  # (new_src, start_line0, end_line0_in_new, how)
    # tier 1/2: exact text (and repaired escapes)
    for tag, o in variants(old):
        cnt = src.count(o)
        if cnt == 1:
            n = transform(tag, new) if tag != "raw" else new
            pos = src.index(o)
            start0 = src.count("\n", 0, pos)
            new_src = src[:pos] + n + src[pos + len(o):]
            result = (new_src, start0, start0 + n.count("\n"), "exact" if tag == "raw" else "repaired")
            break
        if cnt > 1:
            where = []
            p = -1
            for _ in range(min(cnt, 5)):
                p = src.index(o, p + 1)
                where.append(str(src.count("\n", 0, p) + 1))
            print(f"EDIT NOT APPLIED: old occurs {cnt} times in {rel} (lines {', '.join(where)}). "
                  "Add the nearest def/class line or another unique neighbouring line to old and new.")
            return

    if result is None:
        for _tag, n in variants(new):
            hit = find_applied(src_lines, old, n)
            if hit is not None:
                k = len(strip_blank_edges(n.split("\n")))
                print(f"EDIT ALREADY APPLIED: {rel} already contains the new lines (lines {hit + 1}-{hit + k}). "
                      "Do not send it again; continue with the next step.")
                print(numbered(src_lines, hit - 1, hit + k))
                return

    # tier 3: line-based, whitespace/indent-insensitive, then fuzzy
    if result is None:
        best = None
        for tag, o in variants(old):
            ol = strip_blank_edges(o.split("\n"))
            if not ol or len(ol) > len(src_lines):
                continue
            score, i, ratios, second = line_match(src_lines, ol)
            if i >= 0 and (best is None or score > best[0]):
                best = (score, i, ratios, second, ol, tag)
        if best is not None:
            score, i, ratios, second, ol, tag = best
            exactish = all(r == 1.0 for r in ratios)
            ok = (exactish and second < 1.0) or (
                score >= MIN_AVG and min(ratios) >= MIN_LINE and second < score - 0.02)
            if exactish and second >= 1.0:
                print(f"EDIT NOT APPLIED: old matches several places in {rel}. "
                      "Add the nearest def/class line or another unique neighbouring line.")
                return
            if ok:
                real = src_lines[i:i + len(ol)]
                nl = transform(tag, new) if tag != "raw" else new
                nlines = nl.split("\n")
                if nlines and nlines[-1] == "" and nl.endswith("\n"):
                    nlines = nlines[:-1]
                # Shift new by the indentation difference between old and the real lines.
                old_ref = min(indent_of(l) for l in ol if l.strip())
                real_ref = min((indent_of(l) for l in real if l.strip()), default=0)
                ch = "\t" if any(l[:1] == "\t" for l in real) else " "
                out = [] if not nl.strip() else reindent(nlines, real_ref - old_ref, ch)
                new_src_lines = src_lines[:i] + out + src_lines[i + len(ol):]
                result = ("\n".join(new_src_lines), i, i + len(out) - 1,
                          "whitespace" if exactish else "fuzzy")

    if result is None:
        repeat = already_failed(sig)
        remember_failure(sig)
        ol = strip_blank_edges(old.split("\n"))
        c = closest_region(src_lines, ol)
        msg = "EDIT NOT APPLIED: old was not found in " + rel + "."
        if repeat:
            msg += " You already sent this exact edit and it failed; do not send it again."
        print(msg)
        if c is not None:
            print(f"The closest lines in {rel} now are (copy old from these, without the 'N| ' prefix):")
            print(numbered(src_lines, c - CTX, c + len(ol) + CTX - 1))
        else:
            print("Nothing similar exists in the file. Read the right lines with read_file first.")
        return

    new_src, s0, e0, how = result
    err = compile_error(path, new_src)
    if err is not None and compile_error(path, src) is None:
        nl_ = new_src.split("\n")
        ln = (err.lineno or s0 + 1) - 1
        print(f"EDIT NOT APPLIED: the result would not compile ({type(err).__name__}: {err.msg}, line {ln + 1}). "
              f"{rel} is unchanged. Usual causes: wrong indentation, an unclosed bracket, "
              "or code lines missing from new. The rejected result would have been:")
        lo = min(s0, ln) - CTX
        hi = max(e0, ln) + CTX
        print(numbered(nl_, lo, hi))
        return
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(new_src.replace("\n", "\r\n") if crlf else new_src)
    nl_ = new_src.split("\n")
    print(f"EDIT APPLIED to {rel} ({how} match). Lines {s0 + 1}-{e0 + 1} now read:")
    print(numbered(nl_, s0 - 1, e0 + 1))
    if how == "fuzzy":
        print("old did not match exactly: check that these are the lines you meant to change.")
    if err is not None:
        print(f"WARNING: {rel} still does not compile: {err.msg} at line {err.lineno}.")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    try:
        main()
    except Exception as e:  # never crash the agent loop
        print(f"EDIT NOT APPLIED: internal error {type(e).__name__}: {e}. Re-read the lines and try again.")
