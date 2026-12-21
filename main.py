"""Build a worship team packet"""

# Standard imports
from argparse import ArgumentParser, Namespace
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
import logging
import os
import re
import sys

# Library imports
import yaml

# Project imports
from chordpro import REPEAT_PATTERN, ChordProFile, render_chordpro_to_pdf
from config import Config, load_external_config
from tools import run_tool

# Constants
DEFAULT_LINES_PER_SLIDE = 4
SLIDES_TEMPLATE_FILENAME = "template.pptx"
SLIDE_BREAK = "\n---\n"
INSTRUMENTAL_SLIDE = "\n::: notes\n(blank slide)\n:::\n\n---\n"
# Obsidian-style link, e.g. "[[Amazing Grace]]"
WIKILINK_PATTERN = re.compile(r"\[\[(.+)\]\]")


@dataclass(frozen=True)
class Song:
    """A song in the setlist, as described by its Markdown file's frontmatter."""

    name: str
    chordpro_filename: str
    capo: int
    num_lines_per_slide: int


@dataclass(frozen=True)
class SongOutputs:
    """The files generated for one song."""

    name: str
    chords_pdf: str
    capo_chords_pdf: Optional[str]
    lyrics_txt: str
    slides_md: str
    sections: List[str]

    @property
    def guitar_chords_pdf(self) -> str:
        """The capo chart if there is one, else the original chart."""
        return self.capo_chords_pdf or self.chords_pdf


def parse_args() -> Namespace:  # pragma: no cover
    """Parse command line arguments"""
    parser = ArgumentParser(
        description=(
            "Build a worship team packet: render ChordPro songs to chord PDFs, "
            "extract lyrics to Markdown, generate slide decks, and combine the "
            "results into a single packet."
        )
    )
    parser.add_argument(
        "--trace",
        action="store_true",
        help="Also show debug (tracing) output",
    )
    return parser.parse_args()


def setup_logging(trace: bool) -> None:  # pragma: no cover
    """Setup logging for script."""
    logging.basicConfig(
        format=(
            # Timestamp
            "%(asctime)s "
            # Severity of log entry
            "%(levelname)s "
            # module/function:line:
            "%(module)s/%(funcName)s:%(lineno)d: "
            # message
            "%(message)s"
        ),
        level=logging.DEBUG if trace else logging.INFO,
    )


def read_markdown_frontmatter(filepath: str) -> Dict[str, Any]:
    """
    Read a Markdown file and return its YAML frontmatter as a dict.

    The frontmatter must be delimited by lines containing only '---', the
    first of which is the first line of the file.
    """
    with open(filepath, "r", encoding="utf-8") as f:
        lines = f.read().splitlines()
    logging.debug("Read source file: %s", filepath)

    if not lines or lines[0].strip() != "---":
        raise ValueError(f"File does not start with frontmatter '---': {filepath}")
    end_line = next(
        (i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"),
        None,
    )
    if end_line is None:
        raise ValueError(f"No closing '---' found for frontmatter: {filepath}")

    frontmatter = yaml.safe_load("\n".join(lines[1:end_line]))
    if not isinstance(frontmatter, dict):
        raise ValueError(f"Frontmatter is not a valid YAML mapping: {filepath}")
    logging.debug("Parsed frontmatter: %s", frontmatter)

    return frontmatter


def read_capo(song_frontmatter: Dict[str, Any], song_filename: str) -> int:
    """Return the capo fret (0 for none) from a song's frontmatter.

    Reads `capo: N` (0-11). The older `transpose: N` property is still
    accepted, with a warning, and converted to the equivalent capo fret.
    """
    capo = song_frontmatter.get("capo")
    transpose = song_frontmatter.get("transpose")
    if transpose:
        if capo is not None:
            raise ValueError(
                f"{song_filename} sets both 'capo' and 'transpose'; use only 'capo'"
            )
        capo = -int(transpose) % 12
        logging.warning(
            "%s: 'transpose: %s' is deprecated; replace it with 'capo: %d'",
            song_filename,
            transpose,
            capo,
        )
    if capo is None:
        return 0
    if isinstance(capo, bool) or not isinstance(capo, int) or not 0 <= capo <= 11:
        raise ValueError(
            f"'capo' in {song_filename} must be a whole number from 0 to 11, "
            f"not {capo!r}"
        )
    return capo


def load_song(song_link: Any, config: Config) -> Song:
    """Load a song from a setlist entry like '[[Song Name]]'.

    Reads 'Song Name.md' in the music folder, whose frontmatter names the
    ChordPro file (`chordpro`, plain or as a [[link]]) and may set `capo`
    and `num_lines_per_slide`.
    """
    song_link_match = (
        WIKILINK_PATTERN.fullmatch(song_link) if isinstance(song_link, str) else None
    )
    if not song_link_match:
        raise ValueError(
            f'Song {song_link!r} is not in the expected format "[[song filename]]" '
            "(in YAML, the link must be quoted)"
        )
    name = song_link_match.group(1)
    song_filename = name + ".md"
    song_frontmatter = read_markdown_frontmatter(config.music_path(song_filename))

    chordpro_filename = str(song_frontmatter.get("chordpro") or "")
    if not chordpro_filename:
        raise ValueError(
            f"No chordpro specified in frontmatter for song: {song_filename}"
        )
    chordpro_link_match = WIKILINK_PATTERN.fullmatch(chordpro_filename)
    if chordpro_link_match:
        chordpro_filename = chordpro_link_match.group(1)

    song = Song(
        name=name,
        chordpro_filename=chordpro_filename,
        capo=read_capo(song_frontmatter, song_filename),
        num_lines_per_slide=int(
            song_frontmatter.get("num_lines_per_slide") or DEFAULT_LINES_PER_SLIDE
        ),
    )
    logging.debug("Loaded song: %s", song)
    return song


def convert_lyrics_to_slides(lyrics_text: str, num_lines_per_slide: int) -> str:
    """Convert lyrics to Markdown slides for pandoc.

    Slides break at blank lines and after `num_lines_per_slide` lyric lines.
    '(PLAY n TIMES)' repeats the current section's slides n-1 more times,
    '(Instrumental)' becomes a blank slide with a speaker note, ';' splits a
    lyric across two lines, and CCLI/copyright lines never start a new slide.
    """
    markdown_lines: List[str] = []
    section_lines: List[str] = []  # Markdown for the current section, for repeats
    lines_on_slide = 0
    for line in lyrics_text.splitlines():
        # Blank line: end the current slide, if it has anything on it
        if not line.strip():
            if lines_on_slide:
                markdown_lines.append(SLIDE_BREAK)
                lines_on_slide = 0
                section_lines = []
            continue

        # CCLI footer: stays on the current slide even when it is full
        if "ccli" in line.lower() or "©" in line:
            markdown_lines.append(line + "  ")
            section_lines.append(line + "  ")
            lines_on_slide += 1
            continue

        # "(PLAY 3 TIMES)": repeat the current section twice more
        repeat_match = REPEAT_PATTERN.match(line.strip())
        if repeat_match:
            for _ in range(int(repeat_match.group(1)) - 1):
                markdown_lines.append(SLIDE_BREAK)
                markdown_lines.extend(section_lines)
            continue

        # Semicolon splits the lyric into two lines
        if ";" in line:
            line = "  \n".join(part.strip() for part in line.split(";"))

        # "(Instrumental)" is a cue to play without singing: blank slide
        if line.strip() == "(Instrumental)":
            markdown_lines.append(INSTRUMENTAL_SLIDE)
            continue

        # Lyric line, starting a new slide if the current one is full
        if lines_on_slide >= num_lines_per_slide:
            markdown_lines.append(SLIDE_BREAK)
            section_lines.append(SLIDE_BREAK)
            lines_on_slide = 0
        markdown_lines.append(line + "  ")
        section_lines.append(line + "  ")
        lines_on_slide += 1

    return "\n".join(markdown_lines)


def write_text_file(filepath: str, content: str) -> str:
    """Write content to a file and return its path."""
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    logging.debug("Wrote %s", filepath)
    return filepath


def concatenate_files(
    filepaths: List[str], output_filepath: str, separator: str
) -> str:
    """Write the files' contents, each followed by separator, to one file."""
    contents: List[str] = []
    for filepath in filepaths:
        with open(filepath, "r", encoding="utf-8") as f:
            contents.append(f.read() + separator)
    return write_text_file(output_filepath, "".join(contents))


def render_slides_pptx(slides_md_filepath: str, config: Config) -> str:
    """Render a Markdown slides file to a .pptx next to it with pandoc."""
    pptx_filepath = os.path.splitext(slides_md_filepath)[0] + ".pptx"
    run_tool(
        [
            "pandoc",
            slides_md_filepath,
            "--from",
            "markdown",
            "--output",
            pptx_filepath,
            "--reference-doc",
            config.music_path(SLIDES_TEMPLATE_FILENAME),
        ]
    )
    return pptx_filepath


def combine_pdfs(pdf_filepaths: List[str], output_filepath: str) -> None:
    """Combine PDF files into one with pdfunite."""
    run_tool(["pdfunite", *pdf_filepaths, output_filepath])


def process_song(song: Song, config: Config) -> SongOutputs:
    """Render one song's chord charts, lyrics and slides."""
    chordpro_file = ChordProFile.load(
        config.music_path(song.chordpro_filename), config.ccli_license_number
    )
    chords_pdf = render_chordpro_to_pdf(song.chordpro_filename, config)
    capo_chords_pdf = (
        render_chordpro_to_pdf(song.chordpro_filename, config, song.capo)
        if song.capo
        else None
    )
    lyrics_txt = write_text_file(
        config.output_path(song.name + "-lyrics.txt"),
        chordpro_file.lyrics_with_sections,
    )
    slides_md = write_text_file(
        config.output_path(song.name + "-slides.md"),
        convert_lyrics_to_slides(chordpro_file.lyrics, song.num_lines_per_slide),
    )
    render_slides_pptx(slides_md, config)
    logging.debug("Sections for %s: %s", song.name, chordpro_file.sections)
    return SongOutputs(
        name=song.name,
        chords_pdf=chords_pdf,
        capo_chords_pdf=capo_chords_pdf,
        lyrics_txt=lyrics_txt,
        slides_md=slides_md,
        sections=chordpro_file.sections,
    )


def build_packet(songs: List[SongOutputs], config: Config) -> None:
    """Combine the songs' files into the packet files named after the source file."""
    # All charts; original keys only; capo charts where available
    combine_pdfs(
        [
            pdf
            for song in songs
            for pdf in (song.chords_pdf, song.capo_chords_pdf)
            if pdf
        ],
        config.packet_path("-worship-music.pdf"),
    )
    combine_pdfs(
        [song.chords_pdf for song in songs],
        config.packet_path("-non-capo-worship-music.pdf"),
    )
    combine_pdfs(
        [song.guitar_chords_pdf for song in songs],
        config.packet_path("-guitar-worship-music.pdf"),
    )

    concatenate_files(
        [song.lyrics_txt for song in songs], config.packet_path("-lyrics.txt"), "\n\n"
    )
    slides_md = concatenate_files(
        [song.slides_md for song in songs],
        config.packet_path("-slides.md"),
        "\n\n---\n\n",  # Slide break between songs
    )
    render_slides_pptx(slides_md, config)

    write_text_file(
        config.packet_path("-sections.txt"),
        "\n\n".join(
            ["# Section Order"]
            + [f"## {song.name}\n" + "\n".join(song.sections) for song in songs]
        )
        + "\n",
    )


def main() -> None:  # pragma: no cover
    """Main function"""
    args = parse_args()
    setup_logging(args.trace)

    try:
        config = load_external_config()
        song_links = read_markdown_frontmatter(config.source_file).get("songs") or []
        if not isinstance(song_links, list):
            raise ValueError(f"'songs' in {config.source_file} must be a list")
        if not song_links:
            logging.warning("No songs found in frontmatter. Nothing to do.")
            return
        # Load every song first, so mistakes in song files show up before rendering
        songs = [load_song(song_link, config) for song_link in song_links]
        build_packet([process_song(song, config) for song in songs], config)
    except (OSError, RuntimeError, ValueError) as e:
        logging.error("%s", e)
        sys.exit(1)


if __name__ == "__main__":  # pragma: no cover
    main()
