"""Tests for chordpro.py."""

# Standard imports
from typing import List
from unittest import TestCase
from unittest.mock import MagicMock, patch
import os

# Project imports
import chordpro
from tests.helpers import TempFolderTestCase, completed, make_config, write_file


class ChordProFileTest(TempFolderTestCase):
    """Tests for ChordProFile parsing."""

    def load(self, text: str) -> chordpro.ChordProFile:
        """Write text to a ChordPro file and parse it."""
        filepath = write_file(self.folder, "song-G.chordpro", text)
        return chordpro.ChordProFile.load(filepath, "12345")

    def test_missing_ccli_placeholder_raises(self) -> None:
        """A file without the CCLI placeholder is rejected."""
        with self.assertRaises(ValueError):
            self.load("{title: Song}\n[G]Hello\n")

    def test_missing_file_raises(self) -> None:
        """A missing file raises FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            chordpro.ChordProFile.load(os.path.join(self.folder, "nope.chordpro"), "1")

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

    def test_lyrics_with_sections(self) -> None:
        """Section names sit above their lyrics; ' - ' notes are dropped."""
        song = self.load(
            "{title: S}\n{comment: Verse 1}\n[G]Words\n\n"
            "{comment: Chorus - softly}\nMore\n\nCCLI License # %{ccli_license}\n"
        )
        self.assertEqual(
            song.lyrics_with_sections,
            "# S\n\nVerse 1\nWords\n\nChorus\nMore\n\nCCLI License # 12345",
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


@patch("tools.subprocess.run", return_value=completed())
class RenderChordProToPdfTest(TempFolderTestCase):
    """Tests for render_chordpro_to_pdf."""

    def render(self, mock_run: MagicMock, filename: str, capo: int = 0) -> List[str]:
        """Render filename with output to /out; check and return the command."""
        pdf = chordpro.render_chordpro_to_pdf(
            filename, make_config(self.folder, "/out"), capo
        )
        command: List[str] = mock_run.call_args.args[0]
        self.assertEqual(command[-3:-1], ["--output", pdf])
        return command

    def test_command_line(self, mock_run: MagicMock) -> None:
        """Without a capo or custom config, the PDF keeps the source basename."""
        self.assertEqual(
            self.render(mock_run, "song-G.chordpro"),
            [
                "chordpro",
                "--config",
                os.path.join(self.folder, "chordpro-config-default.json"),
                "--page-size",
                "letter",
                "--meta=ccli_license=123",
                "--output",
                "/out/song-G.pdf",
                os.path.join(self.folder, "song-G.chordpro"),
            ],
        )

    def test_custom_config_used_when_present(self, mock_run: MagicMock) -> None:
        """A <basename>.json next to the song is passed as a second --config."""
        custom = write_file(self.folder, "song-G.json", "{}")
        command = self.render(mock_run, "song-G.chordpro")
        self.assertEqual(command[3:5], ["--config", custom])

    def test_capo_chart(self, mock_run: MagicMock) -> None:
        """A capo chart is transposed up 12-capo, named for its key, and subtitled."""
        command = self.render(mock_run, "song-Bb.chordpro", 3)
        self.assertEqual(
            command[-7:],
            [
                "--meta=ccli_license=123",
                "--transpose",
                "9",
                "--meta=subtitle=Guitar: Capo 3 to Bb",
                "--output",
                "/out/song-G.pdf",
                os.path.join(self.folder, "song-Bb.chordpro"),
            ],
        )

    def test_capo_chart_transposes_up_for_sharps(self, mock_run: MagicMock) -> None:
        """Capo 2 on a song in A gives G shapes by transposing up 10."""
        command = self.render(mock_run, "how-great-is-our-god-A.chordpro", 2)
        self.assertIn("/out/how-great-is-our-god-G.pdf", command)
        self.assertEqual(
            command[-6:-3], ["--transpose", "10", "--meta=subtitle=Guitar: Capo 2 to A"]
        )

    def test_capo_chart_uses_sharp_key_names(self, mock_run: MagicMock) -> None:
        """Chart keys are spelled with sharps, matching chordpro's chords."""
        command = self.render(mock_run, "song-E.chordpro", 1)
        self.assertIn("/out/song-D#.pdf", command)
        self.assertIn("--transpose", command)
        self.assertEqual(command[command.index("--transpose") + 1], "11")

    def test_capo_chart_requires_key_suffix(self, mock_run: MagicMock) -> None:
        """A capo chart for a file with no key suffix raises ValueError."""
        with self.assertRaises(ValueError):
            chordpro.render_chordpro_to_pdf(
                "song.chordpro", make_config(self.folder, "/out"), 2
            )
        mock_run.assert_not_called()
