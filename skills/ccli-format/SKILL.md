---
name: ccli-format
description: Apply Craig's usual text edits to a ChordPro chart freshly downloaded from CCLI SongSelect (a *-chordpro-<key>.txt file). It removes the {ccli_license} header directive, changes the footer license number to %{ccli_license}, wraps the CCLI footer in {textsize:8}, and adds "# vim: filetype=chordpro". It does not touch the layout or the .json; that's the separate chordpro-fit skill, which Craig runs after he has rearranged the song. Use it when he asks to format, clean up, or "do my usual edits" on a new CCLI or SongSelect chart.
argument-hint: "[chart .txt file or song name]"
---

# Format a CCLI SongSelect ChordPro download

This is step 1 of 2. After it, Craig usually edits the chart by hand: he reorders sections, cuts or repeats choruses, and so on. Then he runs `/chordpro-fit` to make it render on one page. So this skill only does the text edits. Don't fit the layout or write a `.json` here, and don't offer to.

The CCLI license number is supplied at print time, because Craig leads at more than one church and each has its own license. That's why the header directive is removed and the footer uses `%{ccli_license}`.

## Steps

1. **Find the chart.**
   - If the argument is a path, use it.
   - If it's a song name, look for a matching `*-chordpro-*.txt` in the current working directory first. Then look in `~/Documents/Reference/70-79 Arts/77 Music/77.11 Worship Songs/`, if that folder exists on this computer.
   - With no argument, search the same places for `*-chordpro-*.txt` files that don't contain `# vim: filetype=chordpro` (new downloads). Ask which one to format if there's more than one.

2. **Make sure it isn't open in an editor.**
   - If `.<filename>.swp` exists next to the chart, check `pgrep -af "<filename>"`.
   - If vim or gvim has the file open, stop and ask Craig to save and close it first. Writing to it now would clash with his editor.
   - A swap file with no editor running is stale. Mention it, but go ahead.

3. **Run the formatter:**
   ```bash
   python3 -I ~/.claude/skills/ccli-format/format_ccli.py "<chart.txt>"
   ```
   - It saves a backup of the original and prints its path.
   - It's safe to run twice.
   - `--dry-run` shows the diff without writing anything.

4. **Look over the chart for SongSelect quirks the script doesn't handle,** and fix them by hand. Keep the file's CRLF line endings.
   - A directive ChordPro doesn't know, on the same line as a label. For example, `{comment: Verse 3} {keychange: E}` prints as a broken label. Split it into `{comment: Verse 3 (key change to E)}` followed by `{key: E}` on its own line.

5. **Report** the edits made and any hand fixes. Remind him that `/chordpro-fit` will make it fit on one page once he has finished arranging it.

   If the song's note (`<Song Title>.md` in the same folder) has an empty `chordpro:` or `key:` field, offer to fill them in: `chordpro: "[[<chart>.txt]]"`, `key: <key>`.

## What the script changes

- `{ccli_license: …}` lines are removed from the header. `{ccli:}`, `{copyright:}` and `{footer:}` stay.
- `CCLI License # 1234567` in the footer becomes `CCLI License # %{ccli_license}`.
- The footer, from `CCLI Song #` to the end, is wrapped in `{textsize:8}` … `{textsize}`. The older `{textsize 8}` form counts as already wrapped.
- The file ends with a blank line and `# vim: filetype=chordpro`.
- Line endings are kept as they are. SongSelect downloads and nearly all of Craig's charts use Windows (CRLF) endings.
