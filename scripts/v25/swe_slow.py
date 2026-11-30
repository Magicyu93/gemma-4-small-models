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
