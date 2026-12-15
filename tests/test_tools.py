"""Tests for tools.py."""

# Standard imports
from unittest import TestCase
from unittest.mock import MagicMock, patch

# Project imports
from tests.helpers import completed
from tools import run_tool


@patch("tools.subprocess.run")
class RunToolTest(TestCase):
    """Tests for run_tool."""

    def test_success(self, mock_run: MagicMock) -> None:
        """The command is run and its output logged at INFO."""
        mock_run.return_value = completed(stdout="done")
        with self.assertLogs(level="INFO") as logs:
            run_tool(("pdfunite", "a.pdf", "out.pdf"))
        self.assertEqual(mock_run.call_args.args[0], ["pdfunite", "a.pdf", "out.pdf"])
        self.assertIn("pdfunite output: done", logs.output[-1])

    def test_failure_raises_with_output(self, mock_run: MagicMock) -> None:
        """A non-zero exit raises RuntimeError naming the tool and its stderr."""
        mock_run.return_value = completed(returncode=2, stderr="bad file\n")
        with self.assertRaises(RuntimeError) as cm:
            run_tool(["chordpro", "x.cho"])
        self.assertEqual(
            str(cm.exception), "chordpro failed with return code 2\nstderr: bad file"
        )

    def test_missing_tool_raises(self, mock_run: MagicMock) -> None:
        """A tool that is not installed raises FileNotFoundError (an OSError)."""
        mock_run.side_effect = FileNotFoundError("pandoc")
        with self.assertRaises(OSError):
            run_tool(["pandoc"])
