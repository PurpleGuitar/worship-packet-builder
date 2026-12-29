#!/usr/bin/env python3
"""Apply Craig's usual text edits to a ChordPro chart downloaded from CCLI SongSelect.

  * drop the {ccli_license: ...} header directive (the license is supplied at print time)
  * footer "CCLI License # 1234567" -> "CCLI License # %{ccli_license}"
  * wrap the CCLI footer block in {textsize:8} ... {textsize}
  * end the file with "# vim: filetype=chordpro"
  * keep the file's line endings (SongSelect and Craig's charts use Windows CRLF)

Safe to run more than once. Layout (the .json, one page) is a separate step:
see the chordpro-fit skill.

Usage: format_ccli.py SONG.txt [--dry-run]
"""

import argparse
import difflib
import os
import re
import sys
import tempfile

VIM_LINE = "# vim: filetype=chordpro"


def tidy(text):
    """Return (new_text_with_LF, list_of_change_descriptions)."""
    changes = []
    if text.startswith("﻿"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    kept = [l for l in lines if not re.match(r"^\s*\{ccli_license:.*\}\s*$", l)]
    if len(kept) != len(lines):
        changes.append("removed the {ccli_license} header directive")
    lines = kept

    # Drop any existing vim modeline; it is re-added at the very end.
    had_vim = any(l.strip() == VIM_LINE for l in lines)
    lines = [l for l in lines if not re.match(r"^\s*#\s*vim:", l)]

    # Locate the CCLI footer: from the last "CCLI Song #" line to the end.
    start = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].lstrip().startswith("CCLI Song #"):
            start = i
            break

    if start is None:
        changes.append("WARNING: no 'CCLI Song #' footer found; footer left alone")
        body = lines
        footer_out = []
    else:
        body = lines[:start]
        footer = [l for l in lines[start:] if l.strip() and l.strip() != "{textsize}"]
        new_footer = []
        for l in footer:
            nl = re.sub(r"CCLI License #\s*(?:%\{ccli_license\}|\d+)", "CCLI License # %{ccli_license}", l)
            if nl != l:
                changes.append("footer license number -> %{ccli_license}")
            new_footer.append(nl)
        # Is the footer already wrapped?  Look for {textsize:8} just above it.
        while body and not body[-1].strip():
            body.pop()
        if body and re.match(r"^\{textsize[:\s]\s*8\s*\}$", body[-1].strip()):
            body.pop()
        else:
            changes.append("wrapped the CCLI footer in {textsize:8}")
        footer_out = ["{textsize:8}"] + new_footer + ["{textsize}"]

    while body and not body[-1].strip():
        body.pop()

    out = body + [""] + footer_out + ["", VIM_LINE]
    if not had_vim:
        changes.append("added the vim modeline")
    return "\n".join(out) + "\n", changes



def backup_path(path):
    """A timestamped copy location that survives reboots: ~/.cache/chordpro-skills/."""
    import time
    d = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "chordpro-skills")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "%s.%s.orig" % (os.path.basename(path), time.strftime("%Y%m%d-%H%M%S")))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("song", help="the downloaded .txt ChordPro file")
    ap.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    a = ap.parse_args()

    song = os.path.abspath(a.song)
    with open(song, encoding="utf-8", newline="") as f:
        orig = f.read()
    eol = "\r\n" if "\r\n" in orig and orig.count("\r\n") * 2 >= orig.count("\n") else "\n"

    new, changes = tidy(orig)
    new = new.replace("\n", eol)

    print("file:", song)
    for c in dict.fromkeys(changes):
        print("  -", c)
    if new == orig:
        print("  - already formatted; nothing to change")
        return

    if a.dry_run:
        sys.stdout.writelines(difflib.unified_diff(
            orig.replace("\r\n", "\n").splitlines(True), new.replace("\r\n", "\n").splitlines(True),
            "before", "after"))
        return

    backup = backup_path(song)
    with open(backup, "w", encoding="utf-8", newline="") as f:
        f.write(orig)
    with open(song, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    print("backup of the original:", backup)


if __name__ == "__main__":
    main()
