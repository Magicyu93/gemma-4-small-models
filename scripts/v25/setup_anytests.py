def test_roots(base):
    """The folder whose tests the suite step runs: a top-level tests/ (test/, testing/) when there is one, else the
    tests folder inside the package that holds the most test files (rich/tests, src/pkg/tests, pkg/_tests: the layout
    of many scientific packages; none of fastapi, rich, requests, httpx has it)."""
    top = [d for d in ("tests", "test", "testing") if os.path.isdir(os.path.join(base, d))]
    if top:
        return top[:1]
    skip = {"node_modules", "build", "dist", "venv", "docs", "doc", "examples", "site-packages"} | set(COPIES)
    found = []
    for dirpath, dirs, files in os.walk(base):
        rel = os.path.relpath(dirpath, base)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in skip)
        for d in list(dirs):
            if d in ("tests", "test", "testing", "_tests", "unit_tests", "unittests"):
                n = sum(1 for _, _, fs in os.walk(os.path.join(dirpath, d))
                        for f in fs if f.endswith(".py") and (f.startswith("test_") or f.endswith("_test.py")))
                if n:
                    found.append((n, -depth, d if rel == "." else os.path.join(rel, d)))
                dirs.remove(d)
        if depth >= 3:
            dirs[:] = []
    found.sort(reverse=True)
    return [found[0][2]] if found else []


