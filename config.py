"""External runtime configuration helpers."""

from dataclasses import dataclass
import logging
import os


@dataclass(frozen=True)
class Config:
    """External configuration loaded from environment variables."""

    source_file: str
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


def load_external_config() -> Config:
    """Load required external configuration from environment variables."""

    # Worship packet source file
    source_file = os.getenv("WORSHIP_PACKET_SOURCE_FILE")
    if not source_file:
        raise ValueError("WORSHIP_PACKET_SOURCE_FILE environment variable not set")
    source_file_basename_without_ext, _ = os.path.splitext(
        os.path.basename(source_file)
    )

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

    config = Config(
        source_file=source_file,
        source_file_basename_without_ext=source_file_basename_without_ext,
        music_folder=music_folder,
        output_folder=output_folder,
        ccli_license_number=ccli_license_number,
    )
    logging.debug("Loaded external config: %s", config)
    return config
