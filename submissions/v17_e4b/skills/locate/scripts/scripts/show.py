"""Print several line ranges of files in /workspace in one call (v14 locator; run as `python3 /tmp/show.py ...`).

usage: python3 /tmp/show.py FILE:START-END [FILE:START-END ...]
Each range is printed under a header line `### FILE lines START-END (of TOTAL)` and then the raw lines, WITHOUT
line-number prefixes, so the executor can copy them into edit_file's old_string exactly. At most MAX_RANGES ranges,
MAX_SPAN lines each and MAX_TOTAL lines in all (the context the planner and executor share is small).
"""
import os
import re
import sys

WS = "/workspace"
MAX_RANGES = 6
MAX_SPAN = 80
MAX_TOTAL = 260


def parse(arg):
    m = re.match(r"^(.+?):(\d+)(?:-(\d+))?$", arg.strip())
    if not m:
        return None
    path = m.group(1)
    if path.startswith(WS + "/"):
        path = path[len(WS) + 1:]
    start = int(m.group(2))
    end = int(m.group(3)) if m.group(3) else start + 40
    if end < start:
        start, end = end, start
    return path, max(1, start), end


def main():
    args = [a for a in sys.argv[1:] if a != "--"]
    if not args:
        print("usage: python3 /tmp/show.py FILE:START-END [FILE:START-END ...]  (up to %d ranges)" % MAX_RANGES)
        return
    total = 0
    notes = []
    for arg in args[:MAX_RANGES]:
        r = parse(arg)
        if not r:
            notes.append("skipped %r: write each range as FILE:START-END" % arg)
            continue
        path, start, end = r
        full = os.path.join(WS, path)
        if not os.path.isfile(full):
            notes.append("skipped %s: no such file in /workspace" % path)
            continue
        lines = open(full, encoding="utf-8", errors="replace").read().splitlines()
        if start > len(lines):
            notes.append("skipped %s:%d-%d: the file has only %d lines" % (path, start, end, len(lines)))
            continue
        end = min(end, len(lines), start + MAX_SPAN - 1)
        if total >= MAX_TOTAL:
            notes.append("skipped %s:%d-%d: %d lines already printed" % (path, start, end, MAX_TOTAL))
            continue
        end = min(end, start + (MAX_TOTAL - total) - 1)
        print("### %s lines %d-%d (of %d)" % (path, start, end, len(lines)))
        print("\n".join(lines[start - 1:end]))
        total += end - start + 1
    if len(args) > MAX_RANGES:
        notes.append("only the first %d ranges were printed" % MAX_RANGES)
    for n in notes:
        print("note: " + n)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never crash: always give the model a usable answer
        print("show.py failed (%s: %s); write each range as FILE:START-END, or use git grep -n." % (type(exc).__name__, str(exc)[:160]))
