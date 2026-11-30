#!/usr/bin/env python3
"""Add the "your own change" note to a submission's swe.py (both skill copies when there are two): when `view` shows
lines that the agent's own landed edit changed, the closing bracket line says so. Why: in the edit loops that cost
solvable tasks, the edits after a first landed edit use the text from BEFORE that edit as old_string (stale).
usage: add_stale_note.py <submission dir>
"""
import ast, glob, sys
NOTE = ("lines %d-%d above are your own change, already applied: to change them again, copy old_string from this "
        "output, not from the text before your change")
for f in glob.glob(sys.argv[1] + "/skills/**/swe.py", recursive=True):
    p = open(f).read()
    if "VIEW_NOTE" in p:
        continue
    old = '''    print("%s lines %d-%d of %d (exact file text below, no line numbers):" % (path, start, end, n))
    print("\\n".join(lines[start - 1:end]))
'''
    new = old + '''    try:                                   # v19c: lines of this view that the agent's own landed edit changed
        code, d0 = sh(["git", "diff", "-U0", "--no-color", "HEAD", "--", path])
        hunks = []
        for m in re.finditer(r"^@@ -\\d+(?:,\\d+)? \\+(\\d+)(?:,(\\d+))? @@", d0, re.M):
            a = int(m.group(1))
            b = a + max(int(m.group(2) if m.group(2) is not None else 1), 1) - 1
            if a <= end and b >= start:
                hunks.append((a, b))
        if hunks and not is_protected(path):
            global VIEW_NOTE
            VIEW_NOTE = %r %% (hunks[0][0], hunks[-1][1])
    except Exception:
        pass
''' % NOTE
    assert p.count(old) == 1, f
    p = p.replace(old, new)
    old = '''    print("[%dm%02ds of 8m used; %s]" % (used // 60, used % 60, hint))'''
    new = '''    if VIEW_NOTE:
        hint = hint + "; " + VIEW_NOTE
    print("[%dm%02ds of 8m used; %s]" % (used // 60, used % 60, hint))'''
    assert p.count(old) == 1, f
    p = p.replace(old, new)
    old = "\n# ----------------------------------------------------------------------------------------------- view\n"
    assert p.count(old) == 1, f
    p = p.replace(old, "\nVIEW_NOTE = \"\"      # set by view when it shows lines the agent itself changed (v19c)\n" + old)
    ast.parse(p)
    open(f, "w").write(p)
    print("patched", f)
