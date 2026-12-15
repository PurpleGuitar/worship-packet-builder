"""ChordPro rendering and parsing: PDF generation, transposition, lyric extraction."""

# Standard imports
from typing import List, Optional, Sequence
import logging
import os
import re
import subprocess

# Project imports
from config import Config

# Constants
CHORDPRO_CONFIG_DEFAULT_FILENAME = "chordpro-config-default.json"
CHROMATIC_SHARPS = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
CHROMATIC_FLATS = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
IGNORE_SECTIONS = ["Intro", "Interlude", "Instrumental", "Turnaround", "Outro"]
CCLI_LICENSE_PLACEHOLDER = "CCLI License # %{ccli_license}"


class ChordProFile:
    """A .chordpro file with its raw text and extracted metadata."""

    def __init__(self, path: str, ccli_license_number: str) -> None:
        self.path = path
        self.ccli_license_number = ccli_license_number
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self.text = f.read()
        except Exception as e:
            logging.error("Failed to read ChordPro file %s: %s", self.path, e)
            raise
        if CCLI_LICENSE_PLACEHOLDER not in self.text:
            raise ValueError(
                f"ChordPro file {self.path} is missing CCLI license number placeholder: '{CCLI_LICENSE_PLACEHOLDER}'"
            )
        self.title = self._extract_title()
        self.lyrics = self._extract_lyrics()
        self.sections = self._extract_sections()

    def _extract_title(self) -> str:
        """Extract the title from a `{title: ...}` directive, or empty if absent."""
        for line in self.text.splitlines():
            if line.startswith("{title:"):
                return line[len("{title:") :].strip().rstrip("}")
        return ""

    def _extract_lyrics(self) -> str:
        """Extract lyrics, removing chord annotations."""
        lyrics_lines: List[str] = []
        last_line = ""
        for line in self.text.splitlines():
            # Special: if it's a title directive, write header and continue
            if line.startswith("{title:"):
                title = line[len("{title:") :].strip().rstrip("}")
                lyrics_lines.append(f"# {title}")
                lyrics_lines.append("")  # Blank line after title
                last_line = ""
                continue
            # Ignore comment lines starting with #
            if line.startswith("#"):
                continue
            # Substitute the CCLI license metadata before directives are stripped,
            # mirroring chordpro's `--meta=ccli_license=...` substitution for the PDF.
            line = line.replace("%{ccli_license}", self.ccli_license_number)
            # Replace instrumentals with (Instrumental)
            if re.match(r".*comment.*instrumental.*", line, re.IGNORECASE):
                line = "(Instrumental)"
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

    def _extract_sections(self) -> List[str]:
        """Extract section names."""
        sections: List[str] = []
        for line in self.text.splitlines():
            # Check for "{comment: SectionName}" directive
            section_match = re.match(r"\{comment:\s*(.+?)\s*\}", line, re.IGNORECASE)
            if section_match:
                section_name = section_match.group(1)
                # Ignore comments after the " - "
                section_name = section_name.split(" - ")[0].strip()
                # Ignore sections in the ignore list
                if section_name in IGNORE_SECTIONS:
                    continue
                sections.append(section_name)
            # If line contains "(PLAY x TIMES)" extract the number of repeats
            play_match = re.search(r"\(PLAY\s+(\d+)\s+TIMES\)", line, re.IGNORECASE)
            if play_match:
                repeats = int(play_match.group(1))
                if sections:
                    sections[-1] = f"{sections[-1]} (x{repeats})"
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
    chordpro_basename_without_ext, _ = os.path.splitext(
        os.path.basename(chordpro_filepath)
    )
    key_match = re.search(r"-([A-G][#b]?)$", chordpro_basename_without_ext)
    if not key_match:
        return None
    return key_match.group(1)


def call_chordpro(
    default_config_filepath: str,
    custom_config_filepath: str,
    pdf_filepath: str,
    chordpro_filepath: str,
    ccli_license_number: str,
    extra_args: Sequence[str] = (),
) -> None:
    """Invoke chordpro with the given parameters"""
    # Create command line to process chordpro file
    chordpro_args: List[str] = [
        "chordpro",
        "--config",
        default_config_filepath,
    ]
    if custom_config_filepath != "":
        chordpro_args.extend(["--config", custom_config_filepath])
    chordpro_args.extend(
        [
            "--page-size",
            "letter",
            "--meta=ccli_license=" + ccli_license_number,
            *extra_args,
            "--output",
            pdf_filepath,
            chordpro_filepath,
        ]
    )

    # Invoke chordpro program
    logging.debug("Running chordpro: %s", " ".join(chordpro_args))
    result = subprocess.run(chordpro_args, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        logging.error("chordpro failed with return code %d", result.returncode)
        logging.error("stdout: %s", result.stdout)
        logging.error("stderr: %s", result.stderr)
        raise RuntimeError(f"chordpro failed with return code {result.returncode}")
    if result.stdout:
        logging.info("chordpro output: %s", result.stdout)


def render_chordpro_to_pdf(
    chordpro_filename: str,
    music_folder: str,
    output_folder: str,
    ccli_license_number: str,
    extra_args: Sequence[str] = (),
    pdf_key: str = "",
) -> str:
    """
    Process a single song entry.
    """

    chordpro_filepath = os.path.join(music_folder, chordpro_filename)
    chordpro_basename = os.path.basename(chordpro_filepath)
    chordpro_basename_without_ext, _ = os.path.splitext(chordpro_basename)
    chordpro_basename_without_ext_and_chord = re.sub(
        r"-[A-G][#b]?$", "", chordpro_basename_without_ext
    )

    # Get default config file.
    default_config_filepath = os.path.join(
        music_folder, CHORDPRO_CONFIG_DEFAULT_FILENAME
    )
    logging.debug("Default config filepath: %s", default_config_filepath)

    # Get custom config file.
    chordpro_custom_config_basename = chordpro_basename_without_ext + ".json"
    chordpro_custom_config_filepath = os.path.join(
        music_folder, chordpro_custom_config_basename
    )
    if os.path.isfile(chordpro_custom_config_filepath):
        logging.debug("Found custom config file: %s", chordpro_custom_config_filepath)
        config_filepath = chordpro_custom_config_filepath
    else:
        config_filepath = ""

    # Get PDF filepath
    logging.debug("output_folder: %s", output_folder)
    if pdf_key:
        pdf_filepath = os.path.join(
            output_folder,
            chordpro_basename_without_ext_and_chord + f"-{pdf_key}" + ".pdf",
        )
    else:
        pdf_filepath = os.path.join(
            output_folder, chordpro_basename_without_ext + ".pdf"
        )
    logging.debug("PDF filepath: %s", pdf_filepath)

    # Call chordpro to generate PDF
    call_chordpro(
        default_config_filepath,
        config_filepath,
        pdf_filepath,
        chordpro_filepath,
        ccli_license_number,
        extra_args,
    )

    # Return PDF filename.
    return pdf_filepath


def render_capo_chord_pdf(
    chordpro_filename: str,
    capo: int,
    config: Config,
    expected_key: Optional[str] = None,
) -> str:
    """Render a guitar chart for playing with a capo on fret `capo`.

    The chart is transposed down `capo` semitones from the original key
    encoded in the filename suffix (e.g. '-Bb'), and gets a subtitle like
    'Guitar: Capo 3 to Bb'. If `expected_key` is given and differs from the
    calculated chart key, a warning is logged; the calculated key wins.

    Returns the PDF path.
    """
    original_key = extract_key_from_chordpro_path(chordpro_filename)
    if not original_key:
        raise ValueError(
            f"Cannot make a capo chart for '{chordpro_filename}': "
            "filename does not end with a key suffix like '-G' or '-Bb'."
        )
    chart_key = transpose_key_by_semitones(original_key, -capo)
    logging.debug(
        "Capo %d chart for '%s': %s shapes sound in %s",
        capo,
        chordpro_filename,
        chart_key,
        original_key,
    )
    if expected_key and expected_key != chart_key:
        logging.warning(
            "transpose_key '%s' for '%s' does not match calculated key '%s' "
            "(original %s with capo %d); using calculated key",
            expected_key,
            chordpro_filename,
            chart_key,
            original_key,
            capo,
        )
    return render_chordpro_to_pdf(
        chordpro_filename,
        config.music_folder,
        config.output_folder,
        config.ccli_license_number,
        extra_args=[
            "--transpose",
            str(-capo),
            f"--meta=subtitle=Guitar: Capo {capo} to {original_key}",
        ],
        pdf_key=chart_key,
    )
