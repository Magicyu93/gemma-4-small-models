        if len(hits) > 5:
            # v24p, the in-file side of SWE-agent's search_file (every match, here grouped by function): the function to
            # change holds a matching line in 80% of the cases, but is among the five lines shown in only 60%
            shown_funcs = set(e[:2] for e in (enclosing(dd, i) for kind, i, line in hits[:5]) if e)
            rest, label = collections.Counter(), {}
            for kind, i, line in hits[5:]:
                e = enclosing(dd, i)
                if e and e[:2] not in shown_funcs:
                    rest[e[:2]] += 1
                    label[e[:2]] = e[2]
            if rest:
                top = sorted(sorted(rest.items(), key=lambda kv: (-kv[1], kv[0]))[:8])
                print("  more matches in: " + "; ".join("%s, lines %d-%d (%d)" % (label[k], k[0], k[1], n) for k, n in top))
            else:
                print("  ... %d more matching lines" % (len(hits) - 5))
