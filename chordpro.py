"""ChordPro parsing and rendering: lyrics, section order, chord-chart PDFs."""

# Standard imports
from dataclasses import dataclass
from typing import List, Optional
import logging
import os
import re

# Project imports
from config import Config
from tools import run_tool

# Constants
CHORDPRO_CONFIG_DEFAULT_FILENAME = "chordpro-config-default.json"
CHROMATIC_SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
CHROMATIC_FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
IGNORE_SECTIONS = ["Intro", "Interlude", "Instrumental", "Turnaround", "Outro"]
CCLI_LICENSE_PLACEHOLDER = "CCLI License # %{ccli_license}"
TITLE_DIRECTIVE = "{title:"
# Key suffix at the end of a ChordPro filename without extension, e.g. "song-Bb"
KEY_SUFFIX_PATTERN = re.compile(r"-([A-G][#b]?)$")
# Repeat marker in lyrics, e.g. "(PLAY 3 TIMES)"
REPEAT_PATTERN = re.compile(r"\(PLAY\s+(\d+)\s+TIMES\)", re.IGNORECASE)


@dataclass(frozen=True)
class ChordProFile:
    """The lyrics and section order extracted from a .chordpro file."""

    lyrics: str
    lyrics_with_sections: str
    sections: List[str]

    @classmethod
    def load(cls, path: str, ccli_license_number: str) -> "ChordProFile":
        """Read and parse a .chordpro file, substituting the CCLI license number."""
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        if CCLI_LICENSE_PLACEHOLDER not in text:
            raise ValueError(
                f"ChordPro file {path} is missing the CCLI license placeholder "
                f"'{CCLI_LICENSE_PLACEHOLDER}'"
            )
        return cls(
            lyrics=extract_lyrics(text, ccli_license_number),
            lyrics_with_sections=extract_lyrics(
                text, ccli_license_number, include_sections=True
            ),
            sections=extract_sections(text),
        )


def extract_lyrics(
    text: str, ccli_license_number: str, include_sections: bool = False
) -> str:
    """Extract lyrics as Markdown: title heading, no chords, directives or comments.

    With include_sections, each `{comment: ...}` section name (e.g. "Chorus")
    is kept on its own line above the section's lyrics.
    """
    lyrics_lines: List[str] = []
    last_line = ""
    for line in text.splitlines():
        # Title directive becomes a heading followed by a blank line
        if line.startswith(TITLE_DIRECTIVE):
            title = line[len(TITLE_DIRECTIVE) :].strip().rstrip("}")
            lyrics_lines.extend([f"# {title}", ""])
            last_line = ""
            continue
        # Ignore comment lines starting with #
        if line.startswith("#"):
            continue
        # Substitute the CCLI license metadata before directives are stripped,
        # mirroring chordpro's `--meta=ccli_license=...` substitution for the PDF.
        line = line.replace("%{ccli_license}", ccli_license_number)
        # Replace instrumentals with (Instrumental)
        section_match = re.match(r"\{comment:\s*(.+?)\s*\}", line, re.IGNORECASE)
        if re.match(r".*comment.*instrumental.*", line, re.IGNORECASE):
            line = "(Instrumental)"
        elif include_sections and section_match:
            line = section_match.group(1).split(" - ")[0].strip()
        # Strip directives enclosed in {}
        line = re.sub(r"\{.*?\}", "", line)
        # Remove chord annotations enclosed in []
        line = re.sub(r"\[.*?\]", "", line)
        # Collapse multiple spaces into a single space
        line = re.sub(r"\s+", " ", line)
        # Remove hyphenations " - "
        line = line.replace(" - ", "")
        # Strip leading/trailing whitespace
        line = line.strip()
        # If this line is blank and the last line was blank, skip it
        if not line and not last_line:
            continue
        last_line = line
        lyrics_lines.append(line)
    return "\n".join(lyrics_lines)


def extract_sections(text: str) -> List[str]:
    """Extract the section order from `{comment: ...}` directives.

    Notes after ' - ' and sections in IGNORE_SECTIONS are dropped, and a
    repeat marker like '(PLAY 2 TIMES)' adds ' (x2)' to the previous section.
    """
    sections: List[str] = []
    for line in text.splitlines():
        section_match = re.match(r"\{comment:\s*(.+?)\s*\}", line, re.IGNORECASE)
        if section_match:
            section_name = section_match.group(1).split(" - ")[0].strip()
            if section_name in IGNORE_SECTIONS:
                continue
            sections.append(section_name)
        repeat_match = REPEAT_PATTERN.search(line)
        if repeat_match and sections:
            sections[-1] = f"{sections[-1]} (x{repeat_match.group(1)})"
    return sections


def transpose_key_by_semitones(original_key: str, semitones: int) -> str:
    """Return the key reached by walking `semitones` steps from `original_key`.

    Matches chordpro's convention: positive semitones yield sharp keys,
    negative semitones yield flat keys.
    """
    if original_key in CHROMATIC_SHARPS:
        original_idx = CHROMATIC_SHARPS.index(original_key)
    elif original_key in CHROMATIC_FLATS:
        original_idx = CHROMATIC_FLATS.index(original_key)
    else:
        raise ValueError(f"Unknown key: {original_key}")
    output_scale = CHROMATIC_FLATS if semitones < 0 else CHROMATIC_SHARPS
    return output_scale[(original_idx + semitones) % 12]


def extract_key_from_chordpro_path(chordpro_filepath: str) -> Optional[str]:
    """Extract trailing key suffix from a chordpro filename, e.g. song-Bb."""
    basename_without_ext, _ = os.path.splitext(os.path.basename(chordpro_filepath))
    key_match = KEY_SUFFIX_PATTERN.search(basename_without_ext)
    return key_match.group(1) if key_match else None


def render_chordpro_to_pdf(
    chordpro_filename: str, config: Config, capo: int = 0
) -> str:
    """Render a ChordPro file from the music folder to a PDF in the output folder.

    The chart uses chordpro-config-default.json plus <song basename>.json if
    it exists. With a capo, the chart is transposed from the original key in
    the filename suffix to the key whose shapes sound in it with that capo,
    named for the new key, and subtitled: 'song-Bb' with capo 3 gives
    'song-G.pdf', 'Guitar: Capo 3 to Bb'.

    The capo transposition is done upward (12 - capo semitones, which is the
    same as down `capo`) so chordpro spells accidentals with sharps, the way
    guitarists expect for capo shapes: 'E/G#' with capo 2 becomes 'D/F#',
    not 'D/Gb'.

    Returns the PDF path.
    """
    basename_without_ext, _ = os.path.splitext(os.path.basename(chordpro_filename))
    args = ["chordpro", "--config", config.music_path(CHORDPRO_CONFIG_DEFAULT_FILENAME)]
    custom_config_filepath = config.music_path(basename_without_ext + ".json")
    if os.path.isfile(custom_config_filepath):
        logging.debug("Found custom config file: %s", custom_config_filepath)
        args.extend(["--config", custom_config_filepath])
    args.extend(
        ["--page-size", "letter", f"--meta=ccli_license={config.ccli_license_number}"]
    )

    pdf_basename = basename_without_ext
    if capo:
        original_key = extract_key_from_chordpro_path(chordpro_filename)
        if not original_key:
            raise ValueError(
                f"Cannot make a capo chart for '{chordpro_filename}': "
                "filename does not end with a key suffix like '-G' or '-Bb'."
            )
        semitones = 12 - capo
        chart_key = transpose_key_by_semitones(original_key, semitones)
        logging.debug(
            "Capo %d chart for '%s': %s shapes sound in %s",
            capo,
            chordpro_filename,
            chart_key,
            original_key,
        )
        args.extend(
            [
                "--transpose",
                str(semitones),
                f"--meta=subtitle=Guitar: Capo {capo} to {original_key}",
            ]
        )
        pdf_basename = KEY_SUFFIX_PATTERN.sub(f"-{chart_key}", basename_without_ext)

    pdf_filepath = config.output_path(pdf_basename + ".pdf")
    run_tool([*args, "--output", pdf_filepath, config.music_path(chordpro_filename)])
    return pdf_filepath
