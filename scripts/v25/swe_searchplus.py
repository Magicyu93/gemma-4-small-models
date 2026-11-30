    # v24n, after SWE-agent's search_dir (every matching file with its match count, not only the best few): the files
    # ranked 6-20 as one line, the definition of a query name when its file is not among the five shown, and the names
    # that occur nowhere. The agents' real first queries: a gold file is in the top 5 for 74%, in the top 20 for 87%.
    more = ranked[5:20]
    if more:
        def n_hits(p):
            return sum(1 for line in fs[p].split("\n")
                       if any(uses_re[n].search(line) for n in names) or any(ph.strip() in line for ph in phrases))
        counted = [(p, n_hits(p)) for p in more]
        counted = [(p, k) for p, k in counted if k > 0]
        if counted:
            print("\nOther files that match (number of matching lines): " + ", ".join("%s (%d)" % pk for pk in counted))
    elsewhere = []
    for n in names:
        for p, c in fs.items():
            if p in best:
                continue
            m = defs_re[n].search(c)
            if m:
                elsewhere.append("%s in %s:%d" % (n, p, c.count("\n", 0, m.end()) + 1))
    if elsewhere:
        print("Defined in other files: " + "; ".join(elsewhere[:6]) + (" ..." if len(elsewhere) > 6 else ""))
    missing = [n for n in names if not any(uses_re[n].search(c) for c in fs.values())]
    if missing and len(missing) < len(names):
        print("Not found in any %s file: %s." % ("test" if want_tests else "source", ", ".join(missing[:6])))
