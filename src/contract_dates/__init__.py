"""contract-dates: extract deadlines, renewal windows and key dates from contracts."""

__version__ = "0.1.0"

from .extract import Deadline, Result, Settings, extract_blocks, extract_file, extract_text  # noqa: E402

__all__ = ["Deadline", "Result", "Settings", "__version__", "extract_blocks", "extract_file", "extract_text"]
