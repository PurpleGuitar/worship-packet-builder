"""Tests for config.py."""

# Standard imports
from datetime import date
from unittest import TestCase
from unittest.mock import patch
import os

# Project imports
from config import Config, find_next_service_file, load_external_config
from tests.helpers import TempFolderTestCase, write_file

ENV = {
    "WORSHIP_PACKET_SOURCE_PATH": "/notes/2026-12-20 Sunday.md",
    "WORSHIP_PACKET_MUSIC_FOLDER": "/music",
    "WORSHIP_PACKET_OUTPUT_FOLDER": "/out",
    "WORSHIP_PACKET_CCLI_LICENSE_NUMBER": "12345",
}


class ConfigPathsTest(TestCase):
    """Tests for Config path helpers."""

    def test_paths(self) -> None:
        """Paths are built in the music and output folders."""
        config = Config(
            source_file="/notes/Sunday.md",
            source_file_basename_without_ext="Sunday",
            music_folder="/music",
            output_folder="/out",
            ccli_license_number="1",
        )
        self.assertEqual(config.music_path("a-G.chordpro"), "/music/a-G.chordpro")
        self.assertEqual(config.output_path("a-G.pdf"), "/out/a-G.pdf")
        self.assertEqual(config.packet_path("-lyrics.md"), "/out/Sunday-lyrics.md")


class LoadExternalConfigTest(TestCase):
    """Tests for load_external_config."""

    def test_loads_all_values(self) -> None:
        """All environment variables are read into Config."""
        with patch.dict(os.environ, ENV, clear=True):
            config = load_external_config()
        self.assertEqual(
            config,
            Config(
                source_file="/notes/2026-12-20 Sunday.md",
                source_file_basename_without_ext="2026-12-20 Sunday",
                music_folder="/music",
                output_folder="/out",
                ccli_license_number="12345",
            ),
        )

    def test_each_variable_required(self) -> None:
        """A missing or empty variable raises ValueError naming it."""
        for name in ENV:
            for value in (None, ""):
                env = dict(ENV)
                if value is None:
                    del env[name]
                else:
                    env[name] = value
                with self.subTest(name=name, value=value):
                    with patch.dict(os.environ, env, clear=True):
                        with self.assertRaisesRegex(ValueError, name):
                            load_external_config()

    def test_legacy_source_file_variable(self) -> None:
        """WORSHIP_PACKET_SOURCE_FILE still works, with a warning to rename it."""
        env = dict(ENV)
        env["WORSHIP_PACKET_SOURCE_FILE"] = env.pop("WORSHIP_PACKET_SOURCE_PATH")
        with patch.dict(os.environ, env, clear=True):
            with self.assertLogs(level="WARNING") as logs:
                config = load_external_config()
        self.assertEqual(config.source_file, "/notes/2026-12-20 Sunday.md")
        self.assertIn("rename it to WORSHIP_PACKET_SOURCE_PATH", logs.output[0])

    def test_source_path_wins_over_legacy_variable(self) -> None:
        """When both are set, WORSHIP_PACKET_SOURCE_PATH is used, silently."""
        env = dict(ENV, WORSHIP_PACKET_SOURCE_FILE="/notes/old.md")
        with patch.dict(os.environ, env, clear=True), self.assertNoLogs(
            level="WARNING"
        ):
            config = load_external_config()
        self.assertEqual(config.source_file, "/notes/2026-12-20 Sunday.md")


class SourceFolderTest(TempFolderTestCase):
    """Tests for choosing the next service file from a folder."""

    def setUp(self) -> None:
        super().setUp()
        for filename in (
            "2026-12-08 WA Christmas.md",
            "2026-12-15 WA Chapel.md",
            "2026-12-22 WA Chapel.md",
            "2026-10-13  WA Chapel.md",
            "WA Chapels.md",
            "Recent WA Chapels.md",
            "2026-12-16 notes.txt",
        ):
            write_file(self.folder, filename, "---\nsongs: []\n---\n")
        os.mkdir(os.path.join(self.folder, "2026-12-17 folder.md"))

    def next_file(self, today: date) -> str:
        """Name of the file chosen for today."""
        return os.path.basename(find_next_service_file(self.folder, today))

    def test_service_today(self) -> None:
        """A service today is chosen."""
        self.assertEqual(self.next_file(date(2026, 12, 15)), "2026-12-15 WA Chapel.md")

    def test_next_service_later(self) -> None:
        """Otherwise the next dated .md file is chosen, skipping other files."""
        self.assertEqual(self.next_file(date(2026, 12, 16)), "2026-12-22 WA Chapel.md")
        self.assertEqual(self.next_file(date(2026, 10, 1)), "2026-10-13  WA Chapel.md")

    def test_no_upcoming_service(self) -> None:
        """No service on or after today raises ValueError."""
        with self.assertRaisesRegex(ValueError, "No service files dated 2026-12-23"):
            find_next_service_file(self.folder, date(2026, 12, 23))

    def test_two_services_same_day(self) -> None:
        """Two services on the next date raises ValueError naming both."""
        write_file(self.folder, "2026-12-15 Evening.md", "")
        with self.assertRaisesRegex(
            ValueError, "2026-12-15 Evening.md, 2026-12-15 WA Chapel.md"
        ):
            find_next_service_file(self.folder, date(2026, 12, 10))

    def test_invalid_date_skipped(self) -> None:
        """A file with an impossible date is skipped with a warning."""
        write_file(self.folder, "2026-12-32 Typo.md", "")
        with self.assertLogs(level="WARNING") as logs:
            self.assertEqual(
                self.next_file(date(2026, 12, 16)), "2026-12-22 WA Chapel.md"
            )
        self.assertIn("2026-12-32 Typo.md", logs.output[0])

    def test_load_config_with_folder(self) -> None:
        """A folder in WORSHIP_PACKET_SOURCE_PATH resolves to the next service."""
        env = dict(ENV, WORSHIP_PACKET_SOURCE_PATH=self.folder)
        with patch.dict(os.environ, env, clear=True):
            config = load_external_config(today=date(2026, 12, 16))
        self.assertEqual(
            config.source_file, os.path.join(self.folder, "2026-12-22 WA Chapel.md")
        )
        self.assertEqual(
            config.source_file_basename_without_ext, "2026-12-22 WA Chapel"
        )
