"""Shared test helpers."""

# Standard imports
from typing import Any
from unittest import TestCase
import os
import subprocess
import tempfile

# Project imports
from config import Config


def write_file(folder: str, filename: str, content: str) -> str:
    """Write content to folder/filename and return the full path."""
    filepath = os.path.join(folder, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    return filepath


def completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> Any:
    """Build a CompletedProcess like subprocess.run returns."""
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


def make_config(music_folder: str, output_folder: str) -> Config:
    """Build a Config for a setlist named 'setlist.md'."""
    return Config(
        source_file="/s/setlist.md",
        source_file_basename="setlist.md",
        source_file_basename_without_ext="setlist",
        music_folder=music_folder,
        output_folder=output_folder,
        ccli_license_number="123",
    )


class TempFolderTestCase(TestCase):
    """Base class providing a temporary folder cleaned up after each test."""

    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(temp_dir.cleanup)
        self.folder = temp_dir.name
