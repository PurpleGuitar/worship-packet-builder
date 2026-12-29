#!/usr/bin/env python3
"""Fit a ChordPro chart on one page, or two if one would need a tiny font,
by writing its .json layout.

Writes <song>.json next to <song>.txt; ChordPro loads it automatically when you
run `chordpro <song>.txt`. Font sizes are tried from 15 down to --min-size
(default 11), one column before two at each size:
  1. one page, no wrapped lyric lines, largest font            (preferred)
  2. one page, at most MAX_WRAPS wrapped lines, largest font
  3. two pages, no wrapped lines, largest font (one column preferred)
  4. two pages with a few wraps, then whatever came closest

Two columns: if the chart has no {column_break} of yours, one is inserted before
the labeled section that balances the columns best, marked with the line
"# auto column break (chordpro-fit)". Re-running replaces that marked break;
a {column_break} without the marker is yours and is kept (use --rebreak to let
the script choose anyway).

Two pages in one column: if the page turn splits a section, a {new_page} is
inserted before the latest section that still keeps the song to two pages,
marked "# auto page break (chordpro-fit)" and replaced on later runs. A
{new_page} of your own is kept.

Usage: fit_chordpro.py SONG.txt [--size N] [--columns 1|2] [--min-size N] [--rebreak] [--pdf OUT.pdf] [--dry-run]
"""

import argparse
import collections
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

SIZES = [15, 14, 13, 12, 11, 10]
MAX_WRAPS = 2  # fallback: accept up to this many wrapped lines to keep a bigger font
MIN_SIZE = 11  # never shrink below this to squeeze onto one page; use two pages instead
CHORD_RE = re.compile(
    r"^(?:\|+:?|:?\|+|/|[A-G][#b]?(?:maj|min|m|dim|aug|sus|add|M|\+|°|ø|\d+|b\d+|#\d+|\(|\)|-)*"
    r"(?:/[A-G][#b]?)?|N\.?C\.?|x\d+|\(|\))$"
)


# ------------------------------------------------------------ layout helpers

def section_boundaries(lines):
    """Candidate line indexes to put {column_break} before, with a balance score."""
    # Body = after the header directives, up to the footer {textsize:8}.
    first = next((i for i, l in enumerate(lines)
                  if l.strip() and not l.strip().startswith("{") and not l.startswith("#")
                  or l.strip().startswith("{comment")), None)
    end = next((i for i, l in enumerate(lines) if l.strip().startswith("{textsize:")), len(lines))
    if first is None:
        return []

    def weight(l):
        s = l.strip()
        if not s:
            return 0.5
        if s.startswith("{comment") or s.startswith("{c:"):
            return 1.4
        if s.startswith("{") or s.startswith("#"):
            return 0.0
        has_chord = "[" in s
        lyric = re.sub(r"\[[^\]]*\]", "", s).strip()
        if has_chord and lyric.replace("|", "").strip():
            return 2.0
        return 1.0

    w = [weight(l) for l in lines]
    footer_w = 0.6 * max(0, sum(1 for l in lines[end:] if l.strip() and not l.strip().startswith(("{", "#"))))
    total = sum(w[first:end]) + footer_w

    labeled, unlabeled = [], []
    for i in range(first + 1, end):
        s = lines[i].strip()
        prev_blank = not lines[i - 1].strip()
        is_comment = s.startswith("{comment") or s.startswith("{c:")
        starts_stanza = prev_blank and s and not s.startswith(("{", "#"))
        left = sum(w[first:i])
        if is_comment:
            labeled.append((abs(total - 2 * left), i))
        elif starts_stanza:
            unlabeled.append((abs(total - 2 * left), i))
    # Break before a labeled section ({comment: Verse 2}) so a verse is never
    # split across columns; fall back to bare stanza starts only if the song
    # has almost no labels.
    cands = sorted(labeled) if len(labeled) >= 2 else sorted(labeled + unlabeled)
    return [i for _, i in cands]


AUTO_MARK = "# auto column break (chordpro-fit)"
PAGE_MARK = "# auto page break (chordpro-fit)"
AUTO = {AUTO_MARK: "{column_break}", PAGE_MARK: "{new_page}"}
USER_PAGE = ("{new_page}", "{np}", "{new_physical_page}", "{npp}")


def insert_break(lines, i, page=False):
    before = lines[:i]
    while before and not before[-1].strip():
        before.pop()
    mark = PAGE_MARK if page else AUTO_MARK
    return before + ["", mark, AUTO[mark], ""] + lines[i:]


def remove_breaks(lines, all_breaks=False):
    """Drop column/page breaks this script inserted earlier (plus every column break if all_breaks)."""
    out, i, removed = [], 0, 0
    while i < len(lines):
        s = lines[i].strip()
        hit = False
        if s in AUTO:
            i += 1
            if i < len(lines) and lines[i].strip() == AUTO[s]:
                i += 1
                removed += 1
            hit = True
        elif all_breaks and s in ("{column_break}", "{colb}"):
            i += 1
            removed += 1
            hit = True
        if hit:
            # drop the blank line the break leaves behind, and nothing else
            if out and not out[-1].strip() and i < len(lines) and not lines[i].strip():
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return out, removed


def config_json(size, columns):
    cfg = {}
    if columns == 2:
        cfg["settings"] = {"columns": 2}
    sz = ("%g" % size)
    cfg["pdf"] = {"fonts": {
        "comment": {"description": "sans " + sz},
        "chord": {"description": "sans bold " + sz},
        "text": {"description": "sans " + sz},
    }}
    return json.dumps(cfg, indent=4) + "\n"


def render(txt, cfg, workdir, name, pdf_out):
    base = os.path.join(workdir, name)
    with open(base + ".txt", "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)
    with open(base + ".json", "w", encoding="utf-8") as f:
        f.write(cfg)
    subprocess.run(["chordpro", base + ".txt", "-o", pdf_out],
                   cwd=workdir, capture_output=True, text=True)
    return analyze(pdf_out, txt)


def analyze(pdf, txt):
    """Return (pages, wrapped_lines) for a rendered PDF."""
    if not os.path.exists(pdf):
        return 99, ["(chordpro produced no PDF)"]
    x = subprocess.run(["pdftotext", "-bbox-layout", pdf, "-"],
                       capture_output=True, text=True).stdout
    comments = {m.strip() for m in re.findall(r"\{(?:comment|c):\s*([^}]*)\}", txt)}
    pages = re.split(r"<page ", x)[1:]
    wraps = []
    for page in pages:
        pw = float(re.search(r'width="([\d.]+)"', page).group(1))
        frags = []
        for m in re.finditer(r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="[\d.]+" yMax="([\d.]+)">(.*?)</line>',
                             page, re.S):
            x0, y0, y1 = float(m.group(1)), float(m.group(2)), float(m.group(3))
            words = [html.unescape(w) for w in re.findall(r">([^<]*)</word>", m.group(4))]
            frags.append((x0, round(y0, 1), y1 - y0, words))
        if not frags:
            continue
        heights = sorted(h for *_, h, _ in [(f[0], f[1], f[2], f[3]) for f in frags])
        med = heights[len(heights) // 2]
        half = pw * 0.42
        # Column left edges = most common starting x on each side.
        def mode(xs):
            c = collections.Counter(round(v) for v in xs)
            return c.most_common(1)[0][0] if c else None
        left_edge = mode([f[0] for f in frags if f[0] < half])
        right_edge = mode([f[0] for f in frags if f[0] >= half])
        rows = collections.defaultdict(list)
        for x0, y0, h, words in frags:
            col = 1 if (right_edge is not None and x0 >= right_edge - 3) else 0
            rows[(col, y0)].append((x0, h, words))
        for (col, y0), fr in rows.items():
            words = [w for _, _, ws in fr for w in ws]
            h = max(h for _, h, _ in fr)
            text = " ".join(words)
            if not (0.85 * med <= h <= 1.15 * med):
                continue  # title, footer small print, diagram labels
            if text.strip() in comments:
                continue
            if all(CHORD_RE.match(w) for w in words):
                continue  # chord row
            if not any(sum(ch.isalpha() for ch in w) >= 2 for w in words):
                continue
            edge = right_edge if col else left_edge
            minx = min(x0 for x0, _, _ in fr)
            if edge is not None and 1.5 < minx - edge < 1.2 * h:
                wraps.append(text)
    return len(pages), wraps


def page_tops(pdf):
    """Text of the top content row on each page after the first."""
    x = subprocess.run(["pdftotext", "-bbox-layout", pdf, "-"], capture_output=True, text=True).stdout
    tops = []
    for page in re.split(r"<page ", x)[2:]:
        rows = collections.defaultdict(list)
        hs = []
        for m in re.finditer(r'<line xMin="[\d.]+" yMin="([\d.]+)" xMax="[\d.]+" yMax="([\d.]+)">(.*?)</line>', page, re.S):
            y0, y1 = float(m.group(1)), float(m.group(2))
            hs.append(y1 - y0)
            rows[(round(y0, 1), y1 - y0)].append(" ".join(html.unescape(w) for w in re.findall(r">([^<]*)</word>", m.group(3))))
        if not rows:
            tops.append("")
            continue
        med = sorted(hs)[len(hs) // 2]
        body = sorted(k for k in rows if k[1] >= 0.85 * med)
        tops.append(" ".join(rows[body[0]]).strip() if body else "")
    return tops


def place_page_break(txt, size, workdir):
    """For a one-column, two-page layout, move the page turn to a section boundary.

    Returns (new_txt, label_or_None). Leaves txt alone if Craig placed his own
    {new_page}, or if the turn already falls between sections.
    """
    lines = txt.rstrip("\n").split("\n")
    if any(l.strip() in USER_PAGE for l in lines):
        return txt, None
    cfg = config_json(size, 1)
    pdf = os.path.join(workdir, "pt0.pdf")
    pages, _ = render(txt, cfg, workdir, "pt0", pdf)
    comments = {m.strip() for m in re.findall(r"\{(?:comment|c):\s*([^}]*)\}", txt)}
    if pages != 2 or all(top in comments for top in page_tops(pdf)):
        return txt, None
    labels = [i for i, l in enumerate(lines) if l.strip().startswith(("{comment", "{c:"))]
    first_label = labels[0] if labels else None
    for k, i in enumerate(reversed(labels)):
        if i == first_label:
            break  # a page break before the first section would just waste page 1
        t2 = "\n".join(insert_break(lines, i, page=True)) + "\n"
        p2, w2 = render(t2, cfg, workdir, "pt%d" % (k + 1), os.path.join(workdir, "pt%d.pdf" % (k + 1)))
        if p2 == 2 and not w2:
            return t2, lines[i].strip()
    return txt, None


def fit_layout(txt, workdir, sizes=SIZES, columns=(1, 2), min_size=MIN_SIZE):
    """Pick (size, columns, new_txt, pages, wraps, reason, tried).

    Preference: one page with no wrapped lines at the largest font (never below
    min_size); then one page with a few wraps; then two pages at the largest
    font (one column preferred); then whatever came closest.
    """
    lines = txt.rstrip("\n").split("\n")
    has_break = any(l.strip() in ("{column_break}", "{colb}") for l in lines)
    breaks = [] if has_break else section_boundaries(lines)[:3]
    tried, results = [], []
    n = 0
    sizes = [s for s in sizes if s >= min_size] or sizes[-1:]

    def consider(size, cols, t):
        nonlocal n
        n += 1
        pages, wraps = render(t, config_json(size, cols), workdir, "try%d" % n,
                              os.path.join(workdir, "try%d.pdf" % n))
        tried.append((size, cols, pages, len(wraps)))
        results.append((size, cols, t, pages, wraps))
        return pages, wraps

    one_col_ok = not has_break and 1 in columns  # a column break in one column starts a new page
    two_col_ok = 2 in columns
    for size in sizes:
        if one_col_ok:
            pages, wraps = consider(size, 1, txt)
            if pages == 1 and not wraps:
                return results[-1] + ("fits one page", tried)
        if not two_col_ok:
            continue
        if has_break:
            pages, wraps = consider(size, 2, txt)
            if pages == 1 and not wraps:
                return results[-1] + ("fits one page", tried)
            continue
        for bi in breaks:
            t2 = "\n".join(insert_break(lines, bi)) + "\n"
            pages, wraps = consider(size, 2, t2)
            if pages == 1 and not wraps:
                return results[-1] + ("fits one page", tried)
            if wraps:
                break  # a different break point won't cure wrapping at this size

    def pick(cands, why):
        # largest font, then fewer wraps, then one column
        c = max(cands, key=lambda r: (r[0], -len(r[4]), -r[1]))
        return c + (why, tried)

    c = [r for r in results if r[3] == 1 and len(r[4]) <= MAX_WRAPS]
    if c:
        return pick(c, "one page with a few wrapped lines")
    c = [r for r in results if r[3] == 2 and not r[4]]
    if c:
        return pick(c, "no one-page layout at %g pt or larger; two pages keep the font readable" % min(sizes))
    c = [r for r in results if r[3] == 2 and len(r[4]) <= MAX_WRAPS]
    if c:
        return pick(c, "two pages with a few wrapped lines")
    c = min(results, key=lambda r: (r[3], len(r[4]), -r[0]))
    return c + ("nothing fit well; this came closest", tried)


# ---------------------------------------------------------------------- main


def backup_path(path):
    """A timestamped copy location that survives reboots: ~/.cache/chordpro-skills/."""
    import time
    d = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "chordpro-skills")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "%s.%s.orig" % (os.path.basename(path), time.strftime("%Y%m%d-%H%M%S")))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("song", help="the ChordPro .txt chart")
    ap.add_argument("--size", type=float, help="force this font size instead of searching")
    ap.add_argument("--columns", type=int, choices=(1, 2), help="force one or two columns")
    ap.add_argument("--min-size", type=float, default=MIN_SIZE,
                    help="smallest font worth using to stay on one page (default %(default)g); below it, use two pages")
    ap.add_argument("--rebreak", action="store_true",
                    help="also replace column breaks you placed yourself")
    ap.add_argument("--pdf", help="write a preview PDF of the result here")
    ap.add_argument("--dry-run", action="store_true", help="report the layout it would choose; write nothing")
    a = ap.parse_args()

    for tool in ("chordpro", "pdftotext"):
        if shutil.which(tool) is None:
            sys.exit("%s is not on PATH; it is needed to test layouts" % tool)

    song = os.path.abspath(a.song)
    jpath = os.path.splitext(song)[0] + ".json"
    with open(song, encoding="utf-8", newline="") as f:
        orig = f.read()
    eol = "\r\n" if "\r\n" in orig and orig.count("\r\n") * 2 >= orig.count("\n") else "\n"
    text = orig.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")

    lines, removed = remove_breaks(text.rstrip("\n").split("\n"), all_breaks=a.rebreak)
    base_txt = "\n".join(lines) + "\n"
    user_break = any(l.strip() in ("{column_break}", "{colb}") for l in lines)

    workdir = tempfile.mkdtemp(prefix="chordpro-fit-")
    sizes = [a.size] if a.size else SIZES
    columns = (a.columns,) if a.columns else (1, 2)
    size, cols, new_txt, pages, wraps, reason, tried = fit_layout(
        base_txt, workdir, sizes, columns, a.min_size if not a.size else 0)
    page_label = None
    if cols == 1 and pages == 2:
        new_txt, page_label = place_page_break(new_txt, size, workdir)

    print("file:", song)
    if removed:
        print("  - removed %d earlier break%s (re-placed below if still needed)" % (removed, "" if removed == 1 else "s"))
    if user_break:
        print("  - kept your own {column_break} (use --rebreak to let the script place it)")
    if AUTO_MARK in new_txt:
        after = new_txt.split(AUTO_MARK, 1)[1].split("\n")[2:]
        nxt = next((l.strip() for l in after if l.strip()), "")
        print("  - inserted {column_break} before:", nxt)
    if page_label:
        print("  - inserted {new_page} before:", page_label, "(so no section is split across pages)")
    elif any(l.strip() in USER_PAGE for l in lines):
        print("  - kept your own {new_page}")
    print("layout: %d column%s, font %g -> %d page%s, %d wrapped line%s (%s)" % (
        cols, "" if cols == 1 else "s", size, pages, "" if pages == 1 else "s",
        len(wraps), "" if len(wraps) == 1 else "s", reason))
    for w in wraps:
        print("  wrapped:", w)
    print("  tried (size/columns: pages, wraps): " + ", ".join("%g/%d: %dp %dw" % t for t in tried))

    if a.dry_run:
        return

    new = new_txt.replace("\n", eol)
    if new != orig:
        backup = backup_path(song)
        with open(backup, "w", encoding="utf-8", newline="") as f:
            f.write(orig)
        with open(song, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        print("updated the chart (backup: %s)" % backup)
    cfg = config_json(size, cols)
    old_cfg = open(jpath, encoding="utf-8").read() if os.path.exists(jpath) else None
    if old_cfg != cfg:
        if old_cfg is not None:
            jb = backup_path(jpath)
            with open(jb, "w", encoding="utf-8") as f:
                f.write(old_cfg)
            print("previous layout saved to", jb)
        with open(jpath, "w", encoding="utf-8") as f:
            f.write(cfg)
        print("wrote", jpath)
    else:
        print("layout unchanged:", jpath)

    if a.pdf:
        out = os.path.abspath(a.pdf)
        subprocess.run(["chordpro", song, "-o", out], capture_output=True, text=True,
                       cwd=os.path.dirname(song))
        p, w = analyze(out, new_txt)
        print("preview:", out, "(%d page%s, %d wrapped)" % (p, "" if p == 1 else "s", len(w)))


if __name__ == "__main__":
    main()
