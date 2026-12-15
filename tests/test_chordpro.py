"""Tests for chordpro.py."""

# Standard imports
from typing import Any, List
from unittest import TestCase
from unittest.mock import MagicMock, patch
import os

# Project imports
import chordpro
from config import Config
from tests.helpers import TempFolderTestCase, completed, make_config, write_file


class ChordProFileTest(TempFolderTestCase):
    """Tests for ChordProFile parsing."""

    def load(self, text: str) -> chordpro.ChordProFile:
        """Write text to a ChordPro file and parse it."""
        filepath = write_file(self.folder, "song-G.chordpro", text)
        return chordpro.ChordProFile(filepath, "12345")

    def test_missing_ccli_placeholder_raises(self) -> None:
        """A file without the CCLI placeholder is rejected."""
        with self.assertRaises(ValueError):
            self.load("{title: Song}\n[G]Hello\n")

    def test_missing_file_raises(self) -> None:
        """A missing file raises FileNotFoundError."""
        with self.assertLogs(level="ERROR"), self.assertRaises(FileNotFoundError):
            chordpro.ChordProFile(os.path.join(self.folder, "nope.chordpro"), "1")

    def test_title(self) -> None:
        """Title comes from the {title: ...} directive."""
        song = self.load("{title: Amazing Grace}\nCCLI License # %{ccli_license}\n")
        self.assertEqual(song.title, "Amazing Grace")

    def test_title_absent(self) -> None:
        """Title is empty when there is no title directive."""
        song = self.load("CCLI License # %{ccli_license}\n")
        self.assertEqual(song.title, "")

    def test_lyrics(self) -> None:
        """Chords, directives and comments are stripped; CCLI is substituted."""
        song = self.load(
            "{title: Song A}\n"
            "# a comment line\n"
            "{comment: Verse 1}\n"
            "[G]A - maz - ing  [C]grace how [G]sweet\n"
            "That saved a wretch\n"
            "\n"
            "\n"
            "{comment: Chorus}\n"
            "[G]My chains are gone\n"
            "\n"
            "CCLI License # %{ccli_license}\n"
        )
        self.assertEqual(
            song.lyrics,
            "# Song A\n"
            "\n"
            "Amazing grace how sweet\n"
            "That saved a wretch\n"
            "\n"
            "My chains are gone\n"
            "\n"
            "CCLI License # 12345",
        )

    def test_lyrics_instrumental_comment(self) -> None:
        """An instrumental comment becomes '(Instrumental)'."""
        song = self.load(
            "[G]Line\n\n{comment: Instrumental}\n\nCCLI License # %{ccli_license}\n"
        )
        self.assertEqual(song.lyrics, "Line\n\n(Instrumental)\n\nCCLI License # 12345")

    def test_lyrics_chord_only_line_dropped(self) -> None:
        """A line holding only chords leaves no blank line behind."""
        song = self.load(
            "{title: T}\n[D] [G] [D]\n\n[D]Words\nCCLI License # %{ccli_license}\n"
        )
        self.assertEqual(song.lyrics, "# T\n\nWords\nCCLI License # 12345")

    def test_sections(self) -> None:
        """Sections come from comments; ignored names and ' - ' notes dropped."""
        song = self.load(
            "{comment: Intro}\n"
            "{comment: Verse 1}\n"
            "Line\n"
            "(PLAY 2 TIMES)\n"
            "{comment: Instrumental}\n"
            "{comment: Chorus - softly}\n"
            "{comment: Interlude}\n"
            "{Comment: Bridge}\n"
            "Line (play 3 times)\n"
            "{comment: Turnaround}\n"
            "{comment: Outro}\n"
            "CCLI License # %{ccli_license}\n"
        )
        self.assertEqual(song.sections, ["Verse 1 (x2)", "Chorus", "Bridge (x3)"])

    def test_sections_repeat_before_any_section_ignored(self) -> None:
        """A repeat marker with no section before it is ignored."""
        song = self.load("(PLAY 2 TIMES)\nCCLI License # %{ccli_license}\n")
        self.assertEqual(song.sections, [])


class TransposeKeyTest(TestCase):
    """Tests for transpose_key_by_semitones."""

    def test_up_uses_sharps(self) -> None:
        """Positive semitones produce sharp key names."""
        self.assertEqual(chordpro.transpose_key_by_semitones("Bb", 9), "G")
        self.assertEqual(chordpro.transpose_key_by_semitones("G", 3), "A#")
        self.assertEqual(chordpro.transpose_key_by_semitones("B", 1), "C")

    def test_down_uses_flats(self) -> None:
        """Negative semitones produce flat key names."""
        self.assertEqual(chordpro.transpose_key_by_semitones("Bb", -3), "G")
        self.assertEqual(chordpro.transpose_key_by_semitones("C", -1), "B")
        self.assertEqual(chordpro.transpose_key_by_semitones("A", -1), "Ab")
        self.assertEqual(chordpro.transpose_key_by_semitones("C#", -2), "B")

    def test_unknown_key_raises(self) -> None:
        """An unknown key name raises ValueError."""
        with self.assertRaises(ValueError):
            chordpro.transpose_key_by_semitones("H", 2)


class ExtractKeyTest(TestCase):
    """Tests for extract_key_from_chordpro_path."""

    def test_extracts_key(self) -> None:
        """The key suffix is read from the filename."""
        self.assertEqual(
            chordpro.extract_key_from_chordpro_path("/m/song-Bb.chordpro"), "Bb"
        )
        self.assertEqual(chordpro.extract_key_from_chordpro_path("a-b-F#.cho"), "F#")

    def test_no_key(self) -> None:
        """Filenames without a key suffix give None."""
        self.assertIsNone(chordpro.extract_key_from_chordpro_path("song.chordpro"))
        self.assertIsNone(chordpro.extract_key_from_chordpro_path("song-Am.chordpro"))


class CapoMathTest(TestCase):
    """Tests for capo math helper."""

    def test_capo_for_transpose(self) -> None:
        """Transposing down n semitones (or up 12-n) maps to capo n."""
        self.assertEqual(chordpro.capo_for_transpose(9), 3)
        self.assertEqual(chordpro.capo_for_transpose(-3), 3)
        self.assertEqual(chordpro.capo_for_transpose(-5), 5)


@patch("chordpro.subprocess.run", return_value=completed())
class CallChordProTest(TestCase):
    """Tests for call_chordpro argument construction."""

    def call(self, mock_run: MagicMock, **kwargs: Any) -> List[str]:
        """Call call_chordpro with defaults and return the command line."""
        args: dict[str, Any] = {
            "default_config_filepath": "/m/default.json",
            "custom_config_filepath": "",
            "pdf_filepath": "/o/out.pdf",
            "chordpro_filepath": "/m/song-Bb.chordpro",
            "ccli_license_number": "123",
        }
        args.update(kwargs)
        chordpro.call_chordpro(**args)
        command: List[str] = mock_run.call_args.args[0]
        return command

    def test_command_line(self, mock_run: MagicMock) -> None:
        """Untransposed command line with no custom config."""
        self.assertEqual(
            self.call(mock_run),
            [
                "chordpro",
                "--config",
                "/m/default.json",
                "--page-size",
                "letter",
                "--transpose",
                "0",
                "--meta=ccli_license=123",
                "--output",
                "/o/out.pdf",
                "/m/song-Bb.chordpro",
            ],
        )

    def test_custom_config(self, mock_run: MagicMock) -> None:
        """A custom config is passed as a second --config."""
        command = self.call(mock_run, custom_config_filepath="/m/song-Bb.json")
        self.assertEqual(
            command[:5],
            ["chordpro", "--config", "/m/default.json", "--config", "/m/song-Bb.json"],
        )

    def test_adds_capo_subtitle_meta_when_transposed(self, mock_run: MagicMock) -> None:
        """Transpose adds subtitle metadata with computed capo and original key."""
        command = self.call(mock_run, transpose=9)
        self.assertIn("--meta=subtitle=Guitar: Capo 3 to Bb", command)
        self.assertIn("9", command)

    def test_capo_subtitle_without_key_suffix(self, mock_run: MagicMock) -> None:
        """Without a key suffix the subtitle omits 'to <key>'."""
        command = self.call(
            mock_run, chordpro_filepath="/m/song.chordpro", transpose=-3
        )
        self.assertIn("--meta=subtitle=Guitar: Capo 3", command)

    def test_does_not_add_capo_subtitle_meta_without_transpose(
        self, mock_run: MagicMock
    ) -> None:
        """Zero transpose does not add subtitle metadata."""
        command = self.call(mock_run, transpose=0)
        self.assertFalse(any(arg.startswith("--meta=subtitle=") for arg in command))

    def test_failure_raises(self, mock_run: MagicMock) -> None:
        """A non-zero exit code raises RuntimeError."""
        mock_run.return_value = completed(returncode=2, stderr="boom")
        with self.assertLogs(level="ERROR"), self.assertRaises(RuntimeError):
            self.call(mock_run)


@patch("chordpro.subprocess.run", return_value=completed())
class RenderChordProToPdfTest(TempFolderTestCase):
    """Tests for render_chordpro_to_pdf and render_transposed_chord_pdf."""

    def config(self) -> Config:
        """Build a Config pointing at the temp folder."""
        return make_config(self.folder, "/out")

    def test_pdf_path_and_default_config(self, mock_run: MagicMock) -> None:
        """Untransposed PDF keeps the source basename; no custom config."""
        pdf = chordpro.render_chordpro_to_pdf(
            "song-G.chordpro", self.folder, "/out", "1"
        )
        self.assertEqual(pdf, "/out/song-G.pdf")
        command = mock_run.call_args.args[0]
        self.assertEqual(
            command[1:3],
            ["--config", os.path.join(self.folder, "chordpro-config-default.json")],
        )
        self.assertEqual(command.count("--config"), 1)

    def test_custom_config_used_when_present(self, mock_run: MagicMock) -> None:
        """A <basename>.json next to the song is passed as a custom config."""
        custom = write_file(self.folder, "song-G.json", "{}")
        chordpro.render_chordpro_to_pdf("song-G.chordpro", self.folder, "/out", "1")
        self.assertIn(custom, mock_run.call_args.args[0])

    def test_transposed_without_frontmatter_transpose(
        self, mock_run: MagicMock
    ) -> None:
        """No transpose in frontmatter renders nothing."""
        result = chordpro.render_transposed_chord_pdf(
            "song-G.chordpro", "Song.md", {"transpose": 0}, self.config()
        )
        self.assertIsNone(result)
        mock_run.assert_not_called()

    def test_transposed_pdf_named_for_new_key(self, mock_run: MagicMock) -> None:
        """The transposed PDF replaces the key suffix with the new key."""
        result = chordpro.render_transposed_chord_pdf(
            "song-Bb.chordpro", "Song.md", {"transpose": -3}, self.config()
        )
        self.assertEqual(result, "/out/song-G.pdf")
        self.assertIn("-3", mock_run.call_args.args[0])

    def test_transposed_requires_key_suffix(self, mock_run: MagicMock) -> None:
        """Transposing a file with no key suffix raises ValueError."""
        with self.assertRaises(ValueError):
            chordpro.render_transposed_chord_pdf(
                "song.chordpro", "Song.md", {"transpose": 2}, self.config()
            )
        mock_run.assert_not_called()

    def test_transpose_key_mismatch_warns(self, mock_run: MagicMock) -> None:
        """A frontmatter transpose_key that disagrees is warned about and ignored."""
        with self.assertLogs(level="WARNING") as logs:
            result = chordpro.render_transposed_chord_pdf(
                "song-Bb.chordpro",
                "Song.md",
                {"transpose": -3, "transpose_key": "A"},
                self.config(),
            )
        self.assertEqual(result, "/out/song-G.pdf")
        self.assertIn("does not match", logs.output[0])
        mock_run.assert_called_once()
