---
name: chordpro-fit
description: Make a ChordPro chart (a *-chordpro-<key>.txt file) render on one page. It writes the matching .json layout (font size, one or two columns) and, for two columns, places a {column_break}. Craig runs it after /ccli-format and after he has finished arranging the song (section order, how many choruses), and again whenever he rearranges it. Use it when he asks to fit a chart on one page, lay it out, make it print on one page, or write its json.
argument-hint: "[chart .txt file or song name] [--size N] [--columns 1|2]"
---

# Fit a ChordPro chart on one page

This is step 2 of 2. `/ccli-format` has already cleaned up the text, and Craig has arranged the song the way his team will sing it. Craig renders with plain `chordpro song.txt`, and ChordPro loads `song.json` from the same folder automatically. This skill writes that `.json`, and the fitting is done by `fit_chordpro.py` in this skill's folder.

## Steps

1. **Find the chart.**
   - If the argument is a path, use it.
   - If it's a song name, look for a matching `*-chordpro-*.txt` in the current working directory first. Then look in `~/Documents/Reference/70-79 Arts/77 Music/77.11 Worship Songs/`, if that folder exists on this computer.
   - With no argument, ask which chart to fit. Suggest the most recently modified `*-chordpro-*.txt` there.

2. **Make sure it isn't open in an editor.** The script may add a `{column_break}` line to the chart.
   - If `.<filename>.swp` exists next to the chart, check `pgrep -af "<filename>"`.
   - If vim or gvim has the file open, ask Craig to save and close it first.

3. **Run the fitter.** Put the preview in your scratchpad, and pass along any `--size` / `--columns` Craig gave:
   ```bash
   python3 -I ~/.claude/skills/chordpro-fit/fit_chordpro.py "<chart.txt>" --pdf "<scratchpad>/<name>.pdf"
   ```
   - It always rewrites the `.json`. It saves the previous one first and prints where.
   - **How it fits.** Craig prefers one page, but a readable font matters more. It tries font sizes 15 down to the minimum size, one column before two at each size. The minimum is 11pt by default; `--min-size` changes it. It picks the first of these that works:
     1. one page, no wrapped lyric lines, largest font
     2. one page, at most two wrapped lines, largest font
     3. two pages, no wrapped lines, largest font (one column preferred)
     4. two pages with a few wraps, then whatever came closest

     It prints the reason it chose, and every layout it tried, as `size/columns: pages, wraps`.
   - **Page turns.** When it picks one column on two pages and the page turn would split a section, it inserts `{new_page}` before the latest section that still keeps the song to two pages. It marks it with a `# auto page break (chordpro-fit)` line above it, and replaces it on later runs, just like the auto column break. A `{new_page}` of Craig's (without the marker) is kept.
   - **One column needs no column break.** A `{column_break}` of Craig's rules out one-column layouts, because in one column it starts a new page. If his break is what forces a cramped two-column result, say so.
   - **Column breaks.**
     - For two columns, it inserts `{column_break}` before the labeled section (`{comment: …}`) that balances the columns best. It marks that break with a `# auto column break (chordpro-fit)` line just above it.
     - On a later run, it removes its own marked break and chooses again, so rearranging the song and re-fitting just works.
     - A `{column_break}` without the marker is Craig's, and it's kept. `--rebreak` lets the script replace it anyway.
     - If Craig moves the auto break by hand, he should delete the marker line too. That makes the break his, so it stays put.
   - `--dry-run` reports the layout it would choose without writing anything.

4. **Look at the preview PDF** (Read it) and fix what the script can't:
   - **Lines that run off the right edge,** usually long turnaround or ending bar lines (`[|] [E] [A] [|] …`). Split them into two lines at a bar line, keeping the file's CRLF line endings, then run the fitter again.
   - **A column break in an awkward spot.** Tell Craig, and suggest where it could go instead.
   - **Directives ChordPro doesn't know,** which print as literal text (for example `{keychange: E}`). Fix them as `/ccli-format` describes.

5. **Report back** with:
   - the layout chosen (columns, font, pages, any wrapped lines)
   - where the column break went
   - any fixes you made
   - the preview PDF, sent with SendUserFile

   If it fell back (wrapped lines or two pages), give him the tried list and offer a different trade-off. For example:
   - a bigger font with a few wrapped lines: `--size 13 --columns 2`
   - squeezing onto one page with a smaller font: `--min-size 10`

   When a few very long lyric lines cause the wraps, also suggest splitting them into two lines.
