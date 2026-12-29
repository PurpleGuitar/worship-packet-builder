#!/usr/bin/env python3
"""Fit a ChordPro chart in readable type on one page, or two (never more), by
writing its .json layout.

Writes <song>.json next to <song>.txt. Layouts are tested the way the worship
packet renders them: with chordpro-config-default.json from the chart's folder
(if there), on US Letter, and also transposed for the guitar chart if the song's
note sets `capo` (or the older `transpose`). The first of these that works wins:
  1. one page, no wrapped lyric lines, at --min-size (default 13) or larger
  2. two pages, one column, no wrapped lines, largest font from 16 down to 11,
     with the page turn between sections if that costs at most 2 pt
  3. two pages in two columns, no wrapped lines
  4. at most MAX_WRAPS wrapped lines, then whatever came closest
At each size, normal line spacing is tried before tighter spacing.

Two columns: if the chart has no {column_break} of yours, one is inserted before
the labeled section that balances the columns best, marked with the line
"# auto column break (chordpro-fit)". Re-running replaces that marked break;
a {column_break} without the marker is yours and is kept (use --rebreak to let
the script choose anyway). In one column, your {column_break} is the page turn.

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

SIZES = [16, 15, 14, 13, 12, 11]
SMALL_SIZES = [10, 9]  # last resort, only to keep a long song to two pages
MAX_PAGES = 2  # Craig's hard limit
MAX_WRAPS = 2  # fallback: accept up to this many wrapped lines
MIN_SIZE = 13  # smallest font worth using to stay on one page; below it, use two pages
CLEAN_TURN_COST = 2  # give up at most this many points to turn the page between sections
PAGE_EDGE = 18  # points from the right edge of the page that text must not reach
NORMAL_SPACING, TIGHT_SPACING = 1.2, 1.0  # line spacing; 1.2 is ChordPro's default
SPACINGS = (NORMAL_SPACING, TIGHT_SPACING)
DEFAULT_CONFIG = "chordpro-config-default.json"  # the packet builder's shared settings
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
USER_COLUMN = ("{column_break}", "{colb}")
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


def config_json(size, columns, spacing=NORMAL_SPACING):
    sz = ("%g" % size)
    pdf = {}
    if spacing != NORMAL_SPACING:
        pdf["spacing"] = {"lyrics": spacing, "chords": spacing}
    pdf["fonts"] = {
        "comment": {"description": "sans " + sz},
        "chord": {"description": "sans bold " + sz},
        "text": {"description": "sans " + sz},
    }
    return json.dumps({"settings": {"columns": columns}, "pdf": pdf}, indent=4) + "\n"


def capo_transpose(song):
    """Semitones the packet transposes this chart for guitar (0 if there's no guitar chart).

    Read from the song note in the same folder that links to the chart.
    """
    folder, name = os.path.split(song)
    for f in sorted(os.listdir(folder)):
        if not f.endswith(".md"):
            continue
        with open(os.path.join(folder, f), encoding="utf-8") as fh:
            m = re.match(r"---\r?\n(.*?)\r?\n---", fh.read(), re.S)
        props = dict(re.findall(r"^(chordpro|capo|transpose):[ \t]*(.*?)[ \t]*$", m.group(1), re.M)) if m else {}
        if props.get("chordpro", "").strip("\"'[]") != name:
            continue
        num = lambda k: int(re.sub(r"[\"'+ ]", "", props.get(k, "")) or 0)
        try:
            return (-num("capo") if num("capo") else num("transpose")) % 12
        except ValueError:
            return 0
    return 0


class Renderer:
    """Renders charts as the packet does: shared settings, US Letter, and the guitar key too."""

    def __init__(self, workdir, shared_config=None, transpose=0):
        self.workdir, self.shared, self.count = workdir, shared_config, 0
        self.transposes = [0, transpose] if transpose else [0]

    def command(self, txt_path, json_path, pdf, transpose=0):
        # Naming the configs stops chordpro from also guessing at them
        cmd = ["chordpro"]
        for c in (self.shared, json_path):
            if c:
                cmd += ["--config", c]
        cmd += ["--page-size", "letter", "--meta=ccli_license=0000000"]
        if transpose:
            cmd += ["--transpose", str(transpose)]
        return cmd + ["--output", pdf, txt_path]

    def render(self, txt, cfg):
        """Return (pages, wrapped_lines, pdf): the worse of the original and guitar charts."""
        self.count += 1
        base = os.path.join(self.workdir, "try%d" % self.count)
        with open(base + ".txt", "w", encoding="utf-8", newline="\n") as f:
            f.write(txt)
        with open(base + ".json", "w", encoding="utf-8") as f:
            f.write(cfg)
        worst = None
        for t in self.transposes:
            pdf = "%s-t%d.pdf" % (base, t)
            subprocess.run(self.command(base + ".txt", base + ".json", pdf, t),
                           cwd=self.workdir, capture_output=True, text=True)
            pages, wraps = analyze(pdf, txt, '"columns": 2' in cfg)
            if worst is None or (pages, len(wraps)) > (worst[0], len(worst[1])):
                worst = (pages, wraps, pdf)
        return worst


def squash(text):
    """Text without spaces and with plain quotes, since ChordPro prints curly ones."""
    return re.sub(r"\s", "", text).translate(str.maketrans("\u2018\u2019\u201c\u201d", "''\"\""))


def indented_lyrics(txt):
    """Lyric lines the chart itself indents (spaces removed), which aren't wrapped lines."""
    out = []
    for l in txt.split("\n"):
        lyric = re.sub(r"\[[^\]]*\]", "", l)
        if lyric[:1].isspace() and lyric.strip():
            out.append(squash(lyric))
    return out


def analyze(pdf, txt, two_cols=False):
    """Return (pages, wrapped_lines) for a rendered PDF. Lines that overflow count as wrapped."""
    if not os.path.exists(pdf):
        return 99, ["(chordpro produced no PDF)"]
    x = subprocess.run(["pdftotext", "-bbox-layout", pdf, "-"],
                       capture_output=True, text=True).stdout
    comments = {m.strip() for m in re.findall(r"\{(?:comment|c):\s*([^}]*)\}", txt)}
    indented = indented_lyrics(txt)
    in_footer = False
    pages = re.split(r"<page ", x)[1:]
    wraps = []
    for page in pages:
        pw = float(re.search(r'width="([\d.]+)"', page).group(1))
        frags = []
        for m in re.finditer(r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</line>',
                             page, re.S):
            x0, y0, x1, y1 = (float(m.group(k)) for k in (1, 2, 3, 4))
            words = [html.unescape(w) for w in re.findall(r">([^<]*)</word>", m.group(5))]
            frags.append((x0, round(y0, 1), y1 - y0, words, x1))
        if not frags:
            continue
        heights = sorted(f[2] for f in frags)
        med = heights[len(heights) // 2]
        half = pw * 0.42
        # Column left edges = most common starting x on each side.
        def mode(xs):
            c = collections.Counter(round(v) for v in xs)
            return c.most_common(1)[0][0] if c else None
        left_edge = mode([f[0] for f in frags if f[0] < half])
        right_edge = mode([f[0] for f in frags if f[0] >= half])
        rows = collections.defaultdict(list)
        for x0, y0, h, words, x1 in frags:
            col = 1 if (right_edge is not None and x0 >= right_edge - 3) else 0
            rows[(col, y0)].append((x0, h, words, x1))
        for (col, y0), fr in rows.items():
            words = [w for _, _, ws, _ in fr for w in ws]
            h = max(h for _, h, _, _ in fr)
            text = " ".join(words)
            in_footer = in_footer or text.startswith("CCLI Song")
            if not (0.85 * med <= h <= 1.15 * med):
                continue  # title, footer small print, diagram labels
            if in_footer and not all(CHORD_RE.match(w) for w in words):
                continue  # copyright lines may wrap
            # Bar lines don't wrap: they run into the next column or off the page
            limit = right_edge if two_cols and right_edge and not col else pw - PAGE_EDGE
            if max(x1 for *_, x1 in fr) > limit:
                wraps.append("(runs too far right) " + text)
                continue
            if text.strip() in comments:
                continue
            if all(CHORD_RE.match(w) for w in words):
                continue  # chord row
            if not any(sum(ch.isalpha() for ch in w) >= 2 for w in words):
                continue
            if any(l.startswith(squash(text)) for l in indented):
                continue  # indented on purpose
            edge = right_edge if col else left_edge
            minx = min(x0 for x0, _, _, _ in fr)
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


def place_page_break(txt, size, spacing, renderer, pdf):
    """For a one-column, two-page layout, move the page turn to a section boundary.

    Returns (new_txt, label_or_None, clean). Leaves txt alone if Craig placed his
    own break, or if the turn already falls between sections.
    """
    lines = txt.rstrip("\n").split("\n")
    if any(l.strip() in USER_PAGE + USER_COLUMN for l in lines):
        return txt, None, True
    comments = {m.strip() for m in re.findall(r"\{(?:comment|c):\s*([^}]*)\}", txt)}
    if all(top in comments for top in page_tops(pdf)):
        return txt, None, True
    cfg = config_json(size, 1, spacing)
    labels = [i for i, l in enumerate(lines) if l.strip().startswith(("{comment", "{c:"))]
    # a page break before the first section would just waste page 1
    for i in reversed(labels[1:]):
        t2 = "\n".join(insert_break(lines, i, page=True)) + "\n"
        pages, wraps, _ = renderer.render(t2, cfg)
        if pages == 2 and not wraps:
            return t2, lines[i].strip(), True
    return txt, None, False


Layout = collections.namedtuple("Layout", "size cols spacing txt pages wraps pdf")


def fit_layout(txt, renderer, sizes=None, columns=(1, 2), min_size=MIN_SIZE):
    """Pick (layout, page_break_label, reason, tried); see the module docstring for the order."""
    lines = txt.rstrip("\n").split("\n")
    has_break = any(l.strip() in USER_COLUMN for l in lines)
    breaks = [] if has_break else section_boundaries(lines)[:3]
    done = {}

    def consider(size, cols, spacing, t=txt):
        key = (size, cols, spacing, t)
        if key not in done:
            done[key] = Layout(size, cols, spacing, t, *renderer.render(t, config_json(size, cols, spacing)))
        return done[key]

    def result(layout, why, label=None):
        tried = [(r.size, r.cols, r.spacing, r.pages, len(r.wraps)) for r in done.values()]
        return layout, label, why, tried

    def two_column(size, spacing):
        """Two-column layouts to try, best-balanced break first."""
        if has_break:
            yield consider(size, 2, spacing)
        for bi in breaks:
            r = consider(size, 2, spacing, "\n".join(insert_break(lines, bi)) + "\n")
            yield r
            if r.wraps:
                break  # a different break point won't cure wrapping at this size

    all_sizes = sizes or SIZES
    # 1. One page
    for size in [z for z in all_sizes if sizes or z >= min_size]:
        for spacing in SPACINGS:
            # a column break in one column starts a new page, so it can't fit one page
            if 1 in columns and not has_break:
                r = consider(size, 1, spacing)
                if r.pages == 1 and not r.wraps:
                    return result(r, "fits one page")
            if 2 in columns:
                for r in two_column(size, spacing):
                    if r.pages == 1 and not r.wraps:
                        return result(r, "fits one page")

    for group in ([sizes] if sizes else [SIZES, SMALL_SIZES]):
        # 2. Two pages, one column
        first = None
        for size in group if 1 in columns else []:
            if first and size < first.size - CLEAN_TURN_COST:
                break
            for spacing in SPACINGS:
                r = consider(size, 1, spacing)
                if r.pages > MAX_PAGES or r.wraps:
                    continue
                if r.pages == 1:
                    return result(r, "fits one page")
                first = first or r
                new_txt, label, clean = place_page_break(txt, size, spacing, renderer, r.pdf)
                if clean:
                    return result(r._replace(txt=new_txt), "two pages keep the font readable", label)
        if first:
            return result(first, "two pages keep the font readable, but the page turn splits a section")
        # 3. Two pages, two columns
        for size in group if 2 in columns else []:
            for spacing in SPACINGS:
                for r in two_column(size, spacing):
                    if r.pages <= MAX_PAGES and not r.wraps:
                        return result(r, "two pages in two columns")
        # 4. A few wrapped lines
        few = [r for r in done.values() if r.pages <= MAX_PAGES and len(r.wraps) <= MAX_WRAPS]
        if few:
            return result(max(few, key=lambda r: (r.size, -len(r.wraps), -r.cols, r.spacing)),
                          "a few wrapped lines")
    r = min(done.values(), key=lambda r: (r.pages > MAX_PAGES, r.pages if r.pages > MAX_PAGES else 0,
                                          len(r.wraps), -r.size))
    return result(r, "nothing fit well; this came closest")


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
    user_break = any(l.strip() in USER_COLUMN for l in lines)

    shared = os.path.join(os.path.dirname(song), DEFAULT_CONFIG)
    transpose = capo_transpose(song)
    renderer = Renderer(tempfile.mkdtemp(prefix="chordpro-fit-"),
                        shared if os.path.exists(shared) else None, transpose)
    layout, page_label, reason, tried = fit_layout(
        base_txt, renderer, [a.size] if a.size else None,
        (a.columns,) if a.columns else (1, 2), a.min_size)
    size, cols, spacing, new_txt, pages, wraps, _ = layout

    print("file:", song)
    if removed:
        print("  - removed %d earlier break%s (re-placed below if still needed)" % (removed, "" if removed == 1 else "s"))
    if user_break:
        print("  - kept your own {column_break}%s (use --rebreak to let the script place it)"
              % (" as the page turn" if cols == 1 else ""))
    if transpose:
        print("  - checked the guitar (capo) chart too")
    if AUTO_MARK in new_txt:
        after = new_txt.split(AUTO_MARK, 1)[1].split("\n")[2:]
        nxt = next((l.strip() for l in after if l.strip()), "")
        print("  - inserted {column_break} before:", nxt)
    if page_label:
        print("  - inserted {new_page} before:", page_label, "(so no section is split across pages)")
    elif any(l.strip() in USER_PAGE for l in lines):
        print("  - kept your own {new_page}")
    print("layout: %d column%s, font %g, %s line spacing -> %d page%s, %d wrapped line%s (%s)" % (
        cols, "" if cols == 1 else "s", size, "normal" if spacing == NORMAL_SPACING else "tight", pages, "" if pages == 1 else "s",
        len(wraps), "" if len(wraps) == 1 else "s", reason))
    for w in wraps:
        print("  wrapped:", w)
    if pages > MAX_PAGES:
        print("  WARNING: more than %d pages; the song needs cutting down" % MAX_PAGES)
    print("  tried (size/columns/spacing: pages, wraps): " + ", ".join("%g/%d/%g: %dp %dw" % t for t in tried))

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
    cfg = config_json(size, cols, spacing)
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
        subprocess.run(renderer.command(song, jpath, out), capture_output=True, text=True,
                       cwd=os.path.dirname(song))
        p, w = analyze(out, new_txt, cols == 2)
        print("preview:", out, "(%d page%s, %d wrapped)" % (p, "" if p == 1 else "s", len(w)))


if __name__ == "__main__":
    main()
