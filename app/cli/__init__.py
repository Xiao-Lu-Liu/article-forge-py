"""CLI interface for article-forge.

This package provides the `afpy` command-line interface.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent.parent / ".env")

# Default runtime base directory.
DEFAULT_RUNTIME_BASE = Path(os.environ.get("AFPY_RUNTIME_BASE", "runtime"))


def get_runtime_base() -> Path:
    """Return the runtime base directory."""
    return DEFAULT_RUNTIME_BASE
