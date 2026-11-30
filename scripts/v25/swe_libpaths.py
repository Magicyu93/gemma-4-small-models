def repro_paths(copy):
    """The import path for runs in an attempt's copy: its src/ folder, its root, and a top-level folder that is a
    usual home of packages (lib/, python/, ... or a folder with its own pyproject.toml or setup.py) when it holds a
    package the first two do not provide (lib/pkg, python/pkg). The sandbox makes all top-level folders
    of /workspace importable, so without this a package under lib/ is imported from /workspace itself: the tests of
    an attempt then run the original code, or the other attempt's patch (container check 2026-11-29, fastapi moved
    to lib/). A folder with a child named like a standard-library module is left out: on PYTHONPATH it would hide
    that module, which the sandbox's own path entry (after site-packages) does not."""
    paths = ([os.path.join(copy, "src")] if os.path.isdir(os.path.join(copy, "src")) else []) + [copy]
    have = set()
    for p in paths:
        try:
            have.update(n[:-3] if n.endswith(".py") else n for n in os.listdir(p))
        except OSError:
            pass
    std = set(getattr(sys, "stdlib_module_names", ()))
    try:
        subs = sorted(os.listdir(copy))
    except OSError:
        subs = []
    for sub_dir in subs:
        d = os.path.join(copy, sub_dir)
        if sub_dir.startswith(".") or sub_dir == "src" or not os.path.isdir(d) or sub_dir in TREES \
                or os.path.exists(os.path.join(d, "__init__.py")) or re.match(r"(tests?|testing|docs?|examples?)$", sub_dir):
            continue
        try:
            kids = os.listdir(d)
        except OSError:
            continue
        home = sub_dir.lower() in ("lib", "python", "py", "source", "sources", "pkg", "pkgs", "packages") \
            or "pyproject.toml" in kids or "setup.py" in kids
        if not home:                 # e.g. fastapi's docs_src: packages, but not where the project's code lives
            continue
        for dd in ([os.path.join(d, "src")] if os.path.isdir(os.path.join(d, "src")) else []) + [d]:
            try:
                kk = os.listdir(dd)
            except OSError:
                continue
            pkgs = [k for k in kk if os.path.exists(os.path.join(dd, k, "__init__.py")) and k not in have]
            names = {k[:-3] if k.endswith(".py") else k for k in kk}
            if pkgs and not (names & std):
                paths.append(dd)
                have.update(names)
    return paths
