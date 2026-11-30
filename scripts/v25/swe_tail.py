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


def locate_text(text):
    """v26, while the locate agent works (before the attempt's second setup call): the closing line asks for the
    three-line answer instead of an edit."""
    if os.path.exists(os.path.join(STATE, "fixphase")):
        return text
    age = attempt_age() or 0
    try:
        log = open(CALLS).read()
    except OSError:
        log = ""
    n_calls, n_views = log.count("\n"), log.count('"view"')
    due = age >= LOCATE_SECS or n_calls >= LOCATE_CALLS or (n_views >= 3 and age >= 60)
    hint = ("reply now with your three lines: FILE, LINES and FIX" if due
            else "find the place to change, then reply with the three lines FILE, LINES and FIX")
    return re.sub(r"\[(\d+m\d+s of \S+ used); [^\]\n]*\]\s*$", lambda m: "[%s; %s]\n" % (m.group(1), hint), text)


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
    snap = os.path.join("/tmp/swe_" + tree, "snap")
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
        idx = os.path.join("/tmp/swe_" + tree, "index")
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
    st, ws = "/tmp/swe_" + tree, os.path.join(ROOT, tree)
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
        snap = os.path.join("/tmp/swe_" + meta["tree"], "snap")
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
        for line in open(os.path.join("/tmp/swe_" + tree, "calls")):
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
                other = load_json(os.path.join("/tmp/swe_" + other_t, "meta.json"))
                if other.get("sha"):
                    try:
                        od = open(os.path.join("/tmp/swe_" + other_t, "patch.diff")).read()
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
            shown_text = twin_text(buf.getvalue(), cmd)
            real_out.write(locate_text(shown_text) if SPLIT else shown_text)
        except Exception:
            real_out.write(buf.getvalue().replace("\x01", "").replace("\x02", ""))
        real_out.flush()
    try:
        publish()
    except Exception:
        pass
