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


#---- view block
    if TREE and end - start < 60 and not is_protected(path) and viewed_before(path, start, end):
        global LINE_NOTE
        print("%s lines %d-%d of %d, each with its line number on the left (the numbers are not part of the file):" % (path, start, end, n))
        print(RAW0 + "\n".join("%4d| %s" % (start + i, l) for i, l in enumerate(lines[start - 1:end])) + RAW1)
        LINE_NOTE = ("if edit_file does not apply here, replace whole lines by their numbers instead: run_command with command "
                     "setlines %s FIRST LAST <<'EOF', then the new lines with their indentation, then EOF" % path)
    else:
        print("%s lines %d-%d of %d (exact file text below, no line numbers):" % (path, start, end, n))
        print(RAW0 + "\n".join(lines[start - 1:end]) + RAW1)
