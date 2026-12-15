"""External runtime configuration helpers."""

from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Tuple
import logging
import os
import re

# Date at the start of a service file's name, e.g. "2026-12-20 WA Chapel.md"
SERVICE_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Config:
    """External configuration loaded from environment variables."""

    source_file: str  # The service file, chosen from a folder if one was given
    source_file_basename_without_ext: str
    music_folder: str
    output_folder: str
    ccli_license_number: str

    def music_path(self, filename: str) -> str:
        """Path of a file in the music folder."""
        return os.path.join(self.music_folder, filename)

    def output_path(self, filename: str) -> str:
        """Path of a file in the output folder."""
        return os.path.join(self.output_folder, filename)

    def packet_path(self, suffix: str) -> str:
        """Path of a combined packet file, named after the source file."""
        return self.output_path(self.source_file_basename_without_ext + suffix)


def find_next_service_file(folder: str, today: date) -> str:
    """Return the path of the next service file in folder, on or after today.

    Service files are .md files whose names start with a YYYY-MM-DD date;
    other files are ignored. Two services on the same date is an error.
    """
    upcoming: List[Tuple[date, str]] = []
    for filename in os.listdir(folder):
        date_match = SERVICE_DATE_PATTERN.match(filename)
        if not date_match or not filename.endswith(".md"):
            continue
        if not os.path.isfile(os.path.join(folder, filename)):
            continue
        try:
            service_date = date.fromisoformat(date_match.group())
        except ValueError:
            logging.warning("Skipping %s: not a valid date", filename)
            continue
        if service_date >= today:
            upcoming.append((service_date, filename))

    if not upcoming:
        raise ValueError(f"No service files dated {today} or later in {folder}")
    next_date = min(service_date for service_date, _ in upcoming)
    next_filenames = sorted(name for d, name in upcoming if d == next_date)
    if len(next_filenames) > 1:
        raise ValueError(
            f"More than one service on {next_date} in {folder}: "
            + ", ".join(next_filenames)
        )
    source_file = os.path.join(folder, next_filenames[0])
    logging.info("Using next service file: %s", source_file)
    return source_file


def load_external_config(today: Optional[date] = None) -> Config:
    """Load required external configuration from environment variables.

    WORSHIP_PACKET_SOURCE_PATH may be a service file, or a folder of service
    files, in which case the next one on or after `today` (default: the
    current date) is used.
    """

    # Worship packet source: a service file, or a folder of them
    source_path = os.getenv("WORSHIP_PACKET_SOURCE_PATH")
    if not source_path:
        source_path = os.getenv("WORSHIP_PACKET_SOURCE_FILE")
        if source_path:
            logging.warning(
                "WORSHIP_PACKET_SOURCE_FILE is deprecated; "
                "rename it to WORSHIP_PACKET_SOURCE_PATH"
            )
    if not source_path:
        raise ValueError("WORSHIP_PACKET_SOURCE_PATH environment variable not set")

    # Worship packet music folder (where chordpro files are located)
    music_folder = os.getenv("WORSHIP_PACKET_MUSIC_FOLDER")
    if not music_folder:
        raise ValueError("WORSHIP_PACKET_MUSIC_FOLDER environment variable not set")

    # Worship packet output folder (where generated PDFs will be saved)
    output_folder = os.getenv("WORSHIP_PACKET_OUTPUT_FOLDER")
    if not output_folder:
        raise ValueError("WORSHIP_PACKET_OUTPUT_FOLDER environment variable not set")

    # Church CCLI license number
    ccli_license_number = os.getenv("WORSHIP_PACKET_CCLI_LICENSE_NUMBER")
    if not ccli_license_number:
        raise ValueError(
            "WORSHIP_PACKET_CCLI_LICENSE_NUMBER environment variable not set"
        )

    if os.path.isdir(source_path):
        source_file = find_next_service_file(source_path, today or date.today())
    else:
        source_file = source_path
    source_file_basename_without_ext, _ = os.path.splitext(
        os.path.basename(source_file)
    )

    config = Config(
        source_file=source_file,
        source_file_basename_without_ext=source_file_basename_without_ext,
        music_folder=music_folder,
        output_folder=output_folder,
        ccli_license_number=ccli_license_number,
    )
    logging.debug("Loaded external config: %s", config)
    return config
