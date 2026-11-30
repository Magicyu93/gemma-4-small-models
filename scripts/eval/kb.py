#!/usr/bin/env python3
"""The knowledge base tab of results/run_summary.html: docs/knowledge_base.md -> HTML.

run_summary.py calls render() and puts the result into the page; the page (run_summary_template.html, renderKb)
adds the section list, the search box, the tag filter and the live scores. The format of the source file is
described in the comment at its top. No markdown package is needed: this handles the small subset the file uses
(## sections, ### [tag] entries, paragraphs, - and 1. lists, | tables, ``` code blocks, `code`, **bold**, links,
and the live-score tokens {run:NAME} / {runs:NAME}).

Check the source by hand:  python3 scripts/eval/kb.py      (prints sections, entries per tag, unknown run names)
"""
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "knowledge_base.md"
TAGS = ("rule", "fact", "works", "neutral", "dead end", "open")
TOKEN = re.compile(r"\{(runs?):([\w.\-]+)\}")


def _link(m):
    text, url = m.group(1), m.group(2)
    if not re.match(r"(https?:|#|mailto:)", url):
        url = "../" + url          # paths are written from the repository root; the page lives in results/
    ext = ' target=_blank rel=noopener' if not url.startswith("#") else ""
    return f'<a href="{html.escape(html.unescape(url), quote=True)}"{ext}>{text}</a>'


def inline(s):
    out = []
    for i, part in enumerate(s.split("`")):
        part = html.escape(part, quote=False)
        if i % 2:
            out.append(f"<code>{part}</code>")
            continue
        part = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", part)
        part = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link, part)
        part = TOKEN.sub(lambda m: f'<span class=kbr data-{m.group(1)}="{m.group(2)}"></span>', part)
        out.append(part)
    return "".join(out)


def _is_block_start(l):
    return (l.startswith("```") or l.lstrip().startswith("|") or re.match(r"\s*[-*] ", l)
            or re.match(r"\s*\d+\. ", l))


def blocks(lines):
    """Markdown lines -> list of HTML blocks (strings)."""
    out, i, n = [], 0, len(lines)
    while i < n:
        l = lines[i]
        if not l.strip():
            i += 1
        elif l.startswith("```"):
            j = i + 1
            while j < n and not lines[j].startswith("```"):
                j += 1
            out.append("<pre><code>" + html.escape("\n".join(lines[i + 1:j]), quote=False) + "</code></pre>")
            i = j + 1
        elif l.lstrip().startswith("|"):
            rows = []
            while i < n and lines[i].lstrip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            body = [r for r in rows[1:] if not all(re.fullmatch(r":?-+:?", c) for c in r)]
            out.append("<div class=kbtw><table class=kbtab><thead><tr>" + "".join(f"<th>{inline(c)}</th>" for c in rows[0])
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
                                                           for r in body) + "</tbody></table></div>")
        elif re.match(r"\s*[-*] ", l) or re.match(r"\s*\d+\. ", l):
            ordered = bool(re.match(r"\s*\d+\. ", l))
            mark = r"\s*\d+\. " if ordered else r"\s*[-*] "
            items = []
            while i < n and lines[i].strip() and (re.match(mark, lines[i]) or lines[i].startswith("  ")):
                if re.match(mark, lines[i]):
                    items.append(re.sub(mark, "", lines[i], count=1))
                else:
                    items[-1] += " " + lines[i].strip()
                i += 1
            tag = "ol" if ordered else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>")
        else:
            para = []
            while i < n and lines[i].strip() and not _is_block_start(lines[i]):
                para.append(lines[i].strip())
                i += 1
            text = " ".join(para)
            cls = " class=kbsrc" if text.startswith("Source:") else ""
            out.append(f"<p{cls}>{inline(text)}</p>")
    return out


def slug(s, used):
    base = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60].strip("-") or "entry"
    k, i = base, 2
    while k in used:
        k, i = f"{base}-{i}", i + 1
    used.add(k)
    return k


def parse(text):
    """-> list of sections {title, id, intro: [lines], entries: [{tag, title, id, lines}]}"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    sections, used, cur, entry = [], set(), None, None
    for l in text.splitlines():
        if l.startswith("## "):
            cur = {"title": l[3:].strip(), "id": slug(l[3:], used), "intro": [], "entries": []}
            sections.append(cur)
            entry = None
        elif l.startswith("### ") and cur is not None:
            m = re.match(r"### \[([^\]]+)\]\s*(.*)", l)
            tag, title = (m.group(1).strip().lower(), m.group(2).strip()) if m else ("fact", l[4:].strip())
            # [tag!] = the entry's details start unfolded (for an entry that is mostly a table)
            entry = {"tag": tag.rstrip("!").strip(), "open": tag.endswith("!"), "title": title, "id": slug(title, used), "lines": []}
            cur["entries"].append(entry)
        elif l.startswith("# "):
            continue
        elif entry is not None:
            entry["lines"].append(l)
        elif cur is not None:
            cur["intro"].append(l)
    return sections


def render(path=SOURCE):
    """The HTML the page shows in its Knowledge base tab; '' when the source file is missing."""
    if not path.exists():
        return ""
    out = []
    for s in parse(path.read_text()):
        out.append(f'<section class=kbsec id="kb-{s["id"]}" data-title="{html.escape(s["title"], quote=True)}">'
                   f'<h3>{inline(s["title"])}</h3>')
        out.extend(f"<div class=kbintro>{b}</div>" for b in blocks(s["intro"]))
        for e in s["entries"]:
            bl = blocks(e["lines"])
            lead = bl.pop(0) if bl and bl[0].startswith("<p>") else ""
            more = f"<details><summary>Details and evidence</summary>{''.join(bl)}</details>" if bl else ""
            out.append(f'<article class=kbe id="kb-{e["id"]}" data-tag="{html.escape(e["tag"], quote=True)}"{" data-open=1" if e["open"] else ""}>'
                       f'<h4><span class=kbt>{html.escape(e["tag"])}</span><span>{inline(e["title"])}</span>'
                       f'<a class=kba href="#tab=kb&amp;kb={e["id"]}" title="Link to this entry">#</a></h4>'
                       f'<div class=kbl>{lead}</div>{more}</article>')
        out.append("</section>")
    return "".join(out)


def main():
    text = SOURCE.read_text()
    secs = parse(text)
    by = {}
    for s in secs:
        print(f'{len(s["entries"]):3d}  {s["title"]}')
        for e in s["entries"]:
            by[e["tag"]] = by.get(e["tag"], 0) + 1
            if e["tag"] not in TAGS:
                print(f'     unknown tag [{e["tag"]}]: {e["title"]}')
    print("entries per tag:", ", ".join(f"{t} {by.get(t, 0)}" for t in TAGS))
    res = ROOT / "results"
    names = {p.name for p in res.iterdir() if p.is_dir()}
    for kind, name in sorted(set(TOKEN.findall(re.sub(r"<!--.*?-->|`[^`\n]*`", "", text, flags=re.S)))):
        ok = name in names or (kind == "runs" and any(n.startswith(name + "_r") for n in names))
        if not ok:
            print(f"no run folder for {{{kind}:{name}}}")


if __name__ == "__main__":
    sys.exit(main())
