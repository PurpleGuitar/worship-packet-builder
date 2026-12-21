"""Tests for main.py."""

# Standard imports
from typing import Any, List, Tuple
from unittest import TestCase
from unittest.mock import MagicMock, patch
import os
import subprocess

# Project imports
import main
from config import Config
from tests.helpers import TempFolderTestCase, completed, make_config, write_file


class ReadMarkdownFrontmatterTest(TempFolderTestCase):
    """Tests for read_markdown_frontmatter."""

    def read(self, content: str) -> Any:
        """Write content to a Markdown file and read its frontmatter."""
        return main.read_markdown_frontmatter(write_file(self.folder, "a.md", content))

    def test_parses_frontmatter(self) -> None:
        """YAML between the --- markers is returned as a dict."""
        self.assertEqual(
            self.read('---\nsongs:\n  - "[[A]]"\ntranspose: 2\n---\nBody text\n'),
            {"songs": ["[[A]]"], "transpose": 2},
        )

    def test_missing_file(self) -> None:
        """A missing file raises FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            main.read_markdown_frontmatter(os.path.join(self.folder, "nope.md"))

    def test_no_opening_marker(self) -> None:
        """A file not starting with --- raises ValueError."""
        with self.assertRaises(ValueError):
            self.read("title: x\n---\n")

    def test_no_closing_marker(self) -> None:
        """A file with no closing --- raises ValueError."""
        with self.assertRaises(ValueError):
            self.read("---\ntitle: x\n")

    def test_not_a_mapping(self) -> None:
        """Frontmatter that is not a YAML mapping raises ValueError."""
        with self.assertRaises(ValueError):
            self.read("---\n- a\n- b\n---\n")

    def test_dashes_inside_value(self) -> None:
        """'---' inside a value is not taken as the closing marker."""
        self.assertEqual(
            self.read("---\ntitle: a---b\nx: |\n  ---x\n---\n"),
            {"title": "a---b", "x": "---x"},
        )

    def test_dashes_must_be_on_first_line(self) -> None:
        """A file starting with '----' or '--- x' has no frontmatter."""
        for content in ("----\na: 1\n---\n", "--- x\na: 1\n---\n"):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.read(content)

    def test_markers_may_have_trailing_whitespace(self) -> None:
        """Marker lines with trailing spaces or CRLF line endings are accepted."""
        self.assertEqual(self.read("--- \r\na: 1\r\n---\r\nBody"), {"a": 1})


class ReadCapoTest(TestCase):
    """Tests for read_capo."""

    def test_capo(self) -> None:
        """'capo: N' is returned as is; absent or 0 means no capo."""
        self.assertEqual(main.read_capo({"capo": 3}, "S.md"), 3)
        self.assertEqual(main.read_capo({"capo": 0}, "S.md"), 0)
        self.assertEqual(main.read_capo({}, "S.md"), 0)
        self.assertEqual(main.read_capo({"capo": None}, "S.md"), 0)

    def test_invalid_capo(self) -> None:
        """A capo that is not a whole number from 0 to 11 raises ValueError."""
        for capo in (-1, 12, 2.5, "3", True):
            with self.subTest(capo=capo), self.assertRaises(ValueError):
                main.read_capo({"capo": capo}, "S.md")

    def test_legacy_transpose(self) -> None:
        """'transpose: N' converts to the equivalent capo, with a warning."""
        for transpose, capo in ((-3, 3), (9, 3), (-5, 5), (2, 10)):
            with self.subTest(transpose=transpose):
                with self.assertLogs(level="WARNING") as logs:
                    result = main.read_capo({"transpose": transpose}, "S.md")
                self.assertEqual(result, capo)
                self.assertIn(f"replace it with 'capo: {capo}'", logs.output[0])

    def test_legacy_transpose_zero_ignored(self) -> None:
        """'transpose: 0' or an empty value means no capo, silently."""
        for transpose in (0, None, ""):
            with self.subTest(transpose=transpose), self.assertNoLogs():
                self.assertEqual(main.read_capo({"transpose": transpose}, "S.md"), 0)

    def test_capo_and_transpose_conflict(self) -> None:
        """Setting both capo and transpose raises ValueError."""
        with self.assertRaises(ValueError):
            main.read_capo({"capo": 3, "transpose": -3}, "S.md")


class ConvertLyricsToSlidesTest(TestCase):
    """Tests for convert_lyrics_to_slides."""

    def test_blank_line_breaks_slide(self) -> None:
        """A blank line after lyrics starts a new slide."""
        self.assertEqual(
            main.convert_lyrics_to_slides("a\nb\n\nc", 4), "a  \nb  \n\n---\n\nc  "
        )

    def test_leading_and_repeated_blank_lines(self) -> None:
        """Blank lines with no lyrics before them add no slide break."""
        self.assertEqual(
            main.convert_lyrics_to_slides("\n\na\n\n\nb", 4), "a  \n\n---\n\nb  "
        )

    def test_max_lines_per_slide(self) -> None:
        """Lines beyond num_lines_per_slide start a new slide."""
        self.assertEqual(
            main.convert_lyrics_to_slides("a\nb\nc\nd\ne", 2),
            "a  \nb  \n\n---\n\nc  \nd  \n\n---\n\ne  ",
        )

    def test_semicolon_splits_line(self) -> None:
        """A semicolon splits a lyric into two lines on the same slide."""
        self.assertEqual(main.convert_lyrics_to_slides("x; y\nz", 2), "x  \ny  \nz  ")

    def test_ccli_line_never_breaks(self) -> None:
        """CCLI and copyright lines stay on the slide even when it is full."""
        self.assertEqual(
            main.convert_lyrics_to_slides("a\nCCLI License # 1\n© 2020", 1),
            "a  \nCCLI License # 1  \n© 2020  ",
        )

    def test_instrumental(self) -> None:
        """'(Instrumental)' becomes a blank slide with a speaker note."""
        self.assertEqual(
            main.convert_lyrics_to_slides("a\n\n(Instrumental)\n\nb", 4),
            "a  \n\n---\n\n\n::: notes\n(blank slide)\n:::\n\n---\n\nb  ",
        )

    def test_play_n_times_repeats_section(self) -> None:
        """'(PLAY 3 TIMES)' repeats the section's slides twice more."""
        self.assertEqual(
            main.convert_lyrics_to_slides("a\nb\n(play 3 times)", 4),
            "a  \nb  \n\n---\n\na  \nb  \n\n---\n\na  \nb  ",
        )

    def test_play_n_times_repeats_multi_slide_section(self) -> None:
        """Repeating a section that spans slides keeps its slide breaks."""
        self.assertEqual(
            main.convert_lyrics_to_slides("a\nb\nc\n(PLAY 2 TIMES)", 2),
            "a  \nb  \n\n---\n\nc  \n\n---\n\na  \nb  \n\n---\n\nc  ",
        )


class LoadSongTest(TempFolderTestCase):
    """Tests for load_song."""

    def config(self) -> Config:
        """Build a Config pointing at the temp folder."""
        return make_config(self.folder, self.folder)

    def test_loads_song(self) -> None:
        """Frontmatter fields are read into a Song."""
        write_file(
            self.folder,
            "Song A.md",
            '---\nchordpro: "[[a-Bb.chordpro]]"\ncapo: 3\nnum_lines_per_slide: 2\n---\n',
        )
        self.assertEqual(
            main.load_song("[[Song A]]", self.config()),
            main.Song(
                name="Song A",
                chordpro_filename="a-Bb.chordpro",
                capo=3,
                num_lines_per_slide=2,
            ),
        )

    def test_defaults(self) -> None:
        """A plain chordpro filename, no capo, and 4 lines per slide by default."""
        write_file(self.folder, "Song A.md", "---\nchordpro: a-G.chordpro\n---\n")
        self.assertEqual(
            main.load_song("[[Song A]]", self.config()),
            main.Song("Song A", "a-G.chordpro", capo=0, num_lines_per_slide=4),
        )

    def test_song_name_must_be_wikilink(self) -> None:
        """A song name not in [[...]] form raises ValueError."""
        for link in ("Song A", "[[Song A]] extra", "[[]]"):
            with self.subTest(link=link), self.assertRaises(ValueError):
                main.load_song(link, self.config())

    def test_unquoted_yaml_link(self) -> None:
        """An unquoted [[link]] (parsed by YAML as a list) raises ValueError."""
        with self.assertRaisesRegex(ValueError, "quoted"):
            main.load_song([["Song A"]], self.config())

    def test_missing_song_file(self) -> None:
        """A song with no Markdown file raises FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            main.load_song("[[Song A]]", self.config())

    def test_missing_chordpro_key(self) -> None:
        """A song with no chordpro in its frontmatter raises ValueError."""
        write_file(self.folder, "Song A.md", "---\ncapo: 2\n---\n")
        with self.assertRaises(ValueError):
            main.load_song("[[Song A]]", self.config())


class ProcessSongTest(TempFolderTestCase):
    """Tests for process_song."""

    def test_missing_chordpro_file(self) -> None:
        """A song whose ChordPro file does not exist raises FileNotFoundError."""
        song = main.Song("Song A", "x-G.chordpro", capo=0, num_lines_per_slide=4)
        with self.assertRaises(FileNotFoundError):
            main.process_song(song, make_config(self.folder, self.folder))


SONG_A_CHORDPRO = """\
{title: Song A}
# a comment line
{comment: Verse 1}
[Bb]Amazing [F]grace how [Eb]sweet the [Bb]sound
That saved a wretch like me

{comment: Chorus}
[Bb]My chains are gone; I've been set free

CCLI License # %{ccli_license}
"""

SONG_B_CHORDPRO = """\
{title: Song B}
{comment: Intro}
[D] [G] [D]

{comment: Verse}
[D]Line one
[G]Line two
[A]Line three
(PLAY 2 TIMES)

{comment: Instrumental}

{comment: Chorus - softly}
[D]Hal - le - lu - jah

CCLI License # %{ccli_license}
"""

SONG_A_LYRICS_TXT = (
    "# Song A\n"
    "\n"
    "Verse 1\n"
    "Amazing grace how sweet the sound\n"
    "That saved a wretch like me\n"
    "\n"
    "Chorus\n"
    "My chains are gone; I've been set free\n"
    "\n"
    "CCLI License # 12345"
)

SONG_B_LYRICS_TXT = (
    "# Song B\n"
    "\n"
    "Intro\n"
    "\n"
    "Verse\n"
    "Line one\n"
    "Line two\n"
    "Line three\n"
    "(PLAY 2 TIMES)\n"
    "\n"
    "(Instrumental)\n"
    "\n"
    "Chorus\n"
    "Hallelujah\n"
    "\n"
    "CCLI License # 12345"
)

SONG_A_SLIDES = (
    "# Song A  \n"
    "\n---\n\n"
    "Amazing grace how sweet the sound  \n"
    "That saved a wretch like me  \n"
    "\n---\n\n"
    "My chains are gone  \n"
    "I've been set free  \n"
    "\n---\n\n"
    "CCLI License # 12345  "
)

SONG_B_SLIDES = (
    "# Song B  \n"
    "\n---\n\n"
    "Line one  \n"
    "Line two  \n"
    "\n---\n\n"
    "Line three  \n"
    "\n---\n\n"
    "Line one  \n"
    "Line two  \n"
    "\n---\n\n"
    "Line three  \n"
    "\n---\n\n"
    "\n::: notes\n(blank slide)\n:::\n\n---\n\n"
    "Hallelujah  \n"
    "\n---\n\n"
    "CCLI License # 12345  "
)


class EndToEndTest(TempFolderTestCase):
    """Run main() on a two-song setlist with external tools mocked out."""

    def setUp(self) -> None:
        super().setUp()
        self.music = os.path.join(self.folder, "music")
        self.out = os.path.join(self.folder, "out")
        os.mkdir(self.music)
        os.mkdir(self.out)
        self.source = write_file(
            self.folder,
            "setlist.md",
            '---\nsongs:\n  - "[[Song A]]"\n  - "[[Song B]]"\n---\nNotes\n',
        )
        write_file(
            self.music,
            "Song A.md",
            '---\nchordpro: "[[song-a-Bb.chordpro]]"\ncapo: 3\n---\n',
        )
        write_file(
            self.music,
            "Song B.md",
            "---\nchordpro: song-b-D.chordpro\nnum_lines_per_slide: 2\n---\n",
        )
        write_file(self.music, "song-a-Bb.chordpro", SONG_A_CHORDPRO)
        write_file(self.music, "song-b-D.chordpro", SONG_B_CHORDPRO)
        write_file(self.music, "song-b-D.json", "{}")
        self.env = {
            "WORSHIP_PACKET_SOURCE_PATH": self.source,
            "WORSHIP_PACKET_MUSIC_FOLDER": self.music,
            "WORSHIP_PACKET_OUTPUT_FOLDER": self.out,
            "WORSHIP_PACKET_CCLI_LICENSE_NUMBER": "12345",
        }

    def run_main(self, mock_run: MagicMock) -> List[Tuple[str, ...]]:
        """Run main() and return the external commands it ran."""
        with patch.dict(os.environ, self.env), patch("sys.argv", ["main.py"]), patch(
            "main.setup_logging"
        ):
            main.main()
        return [tuple(call.args[0]) for call in mock_run.call_args_list]

    def m(self, filename: str) -> str:
        """Path in the music folder."""
        return os.path.join(self.music, filename)

    def o(self, filename: str) -> str:
        """Path in the output folder."""
        return os.path.join(self.out, filename)

    def read_output(self, filename: str) -> str:
        """Read a file from the output folder."""
        with open(self.o(filename), "r", encoding="utf-8") as f:
            return f.read()

    @patch("subprocess.run", return_value=completed())
    def test_commands(self, mock_run: MagicMock) -> None:
        """chordpro, pandoc and pdfunite are run with the expected arguments."""
        default_config = self.m("chordpro-config-default.json")
        template = self.m("template.pptx")
        tail = ("--meta=ccli_license=12345", "--output")
        expected = [
            ("chordpro", "--config", default_config, "--page-size", "letter")
            + tail
            + (self.o("song-a-Bb.pdf"), self.m("song-a-Bb.chordpro")),
            ("chordpro", "--config", default_config, "--page-size", "letter")
            + ("--meta=ccli_license=12345", "--transpose", "9")
            + ("--meta=subtitle=Guitar: Capo 3 to Bb", "--output")
            + (self.o("song-a-G.pdf"), self.m("song-a-Bb.chordpro")),
            ("chordpro", "--config", default_config)
            + ("--config", self.m("song-b-D.json"), "--page-size", "letter")
            + tail
            + (self.o("song-b-D.pdf"), self.m("song-b-D.chordpro")),
            ("pandoc", self.o("Song A-slides.md"), "--from", "markdown")
            + ("--output", self.o("Song A-slides.pptx"), "--reference-doc", template),
            ("pandoc", self.o("Song B-slides.md"), "--from", "markdown")
            + ("--output", self.o("Song B-slides.pptx"), "--reference-doc", template),
            ("pandoc", self.o("setlist-slides.md"), "--from", "markdown")
            + ("--output", self.o("setlist-slides.pptx"), "--reference-doc", template),
            (
                "pdfunite",
                self.o("song-a-Bb.pdf"),
                self.o("song-a-G.pdf"),
                self.o("song-b-D.pdf"),
                self.o("setlist-worship-music.pdf"),
            ),
            (
                "pdfunite",
                self.o("song-a-Bb.pdf"),
                self.o("song-b-D.pdf"),
                self.o("setlist-non-capo-worship-music.pdf"),
            ),
            (
                "pdfunite",
                self.o("song-a-G.pdf"),
                self.o("song-b-D.pdf"),
                self.o("setlist-guitar-worship-music.pdf"),
            ),
        ]
        self.assertCountEqual(self.run_main(mock_run), expected)

    @patch("subprocess.run", return_value=completed())
    def test_output_files(self, mock_run: MagicMock) -> None:
        """Lyrics, slides and sections files are written to the output folder."""
        self.run_main(mock_run)
        self.assertEqual(self.read_output("Song A-lyrics.txt"), SONG_A_LYRICS_TXT)
        self.assertEqual(self.read_output("Song B-lyrics.txt"), SONG_B_LYRICS_TXT)
        self.assertEqual(
            self.read_output("setlist-lyrics.txt"),
            SONG_A_LYRICS_TXT + "\n\n" + SONG_B_LYRICS_TXT + "\n\n",
        )
        self.assertEqual(self.read_output("Song A-slides.md"), SONG_A_SLIDES)
        self.assertEqual(self.read_output("Song B-slides.md"), SONG_B_SLIDES)
        self.assertEqual(
            self.read_output("setlist-slides.md"),
            SONG_A_SLIDES + "\n\n---\n\n" + SONG_B_SLIDES + "\n\n---\n\n",
        )
        self.assertEqual(
            self.read_output("setlist-sections.txt"),
            "# Section Order\n"
            "\n"
            "## Song A\n"
            "Verse 1\n"
            "Chorus\n"
            "\n"
            "## Song B\n"
            "Verse (x2)\n"
            "Chorus\n",
        )

    @patch("subprocess.run", return_value=completed())
    def test_no_songs(self, mock_run: MagicMock) -> None:
        """An empty setlist runs nothing and writes nothing."""
        write_file(self.folder, "setlist.md", "---\nsongs: []\n---\n")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(self.run_main(mock_run), [])
        self.assertEqual(os.listdir(self.out), [])

    @patch("subprocess.run")
    def test_tool_failure_exits(self, mock_run: MagicMock) -> None:
        """A failing external tool makes main() exit with status 1."""
        mock_run.return_value = subprocess.CompletedProcess([], 1, "", "boom")
        with self.assertLogs(level="ERROR"), self.assertRaises(SystemExit) as cm:
            self.run_main(mock_run)
        self.assertEqual(cm.exception.code, 1)

    @patch("subprocess.run", return_value=completed())
    def test_missing_env_exits(self, mock_run: MagicMock) -> None:
        """Missing configuration makes main() exit with status 1."""
        del self.env["WORSHIP_PACKET_MUSIC_FOLDER"]
        with patch.dict(os.environ, {}, clear=True):
            with self.assertLogs(level="ERROR"), self.assertRaises(SystemExit) as cm:
                self.run_main(mock_run)
        self.assertEqual(cm.exception.code, 1)
        mock_run.assert_not_called()
