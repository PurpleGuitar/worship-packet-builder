"""Tests for config.py."""

# Standard imports
from unittest import TestCase
from unittest.mock import patch
import os

# Project imports
from config import Config, load_external_config

ENV = {
    "WORSHIP_PACKET_SOURCE_FILE": "/notes/2026-12-20 Sunday.md",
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
