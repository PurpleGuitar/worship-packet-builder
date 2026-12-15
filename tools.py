"""Run external command-line tools (chordpro, pandoc, pdfunite)."""

# Standard imports
from typing import Sequence
import logging
import subprocess


def run_tool(args: Sequence[str]) -> None:
    """Run an external tool, raising RuntimeError if it exits with an error."""
    logging.debug("Running: %s", " ".join(args))
    result = subprocess.run(list(args), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        message = f"{args[0]} failed with return code {result.returncode}"
        for stream_name, output in (
            ("stdout", result.stdout),
            ("stderr", result.stderr),
        ):
            if output.strip():
                message += f"\n{stream_name}: {output.strip()}"
        raise RuntimeError(message)
    if result.stdout:
        logging.info("%s output: %s", args[0], result.stdout)
