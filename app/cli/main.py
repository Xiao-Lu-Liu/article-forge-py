"""Main CLI entry point for afpy command.

Defines the top-level command group and imports subcommands.
"""

from __future__ import annotations

import os
from pathlib import Path

import click
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent.parent / ".env")

# Default runtime base directory.
DEFAULT_RUNTIME_BASE = Path(os.environ.get("AFPY_RUNTIME_BASE", "runtime"))


def get_runtime_base() -> Path:
    """Return the runtime base directory."""
    return DEFAULT_RUNTIME_BASE


@click.group()
@click.version_option(version="0.1.0")
def afpy():
    """Article Forge - Multi-agent writing workflow CLI.

    Use this CLI to create, manage, and monitor article workflows,
    runs, and approvals.
    """
    pass


def _register_subcommands():
    """Register subcommands lazily to avoid circular imports."""
    # Import here to avoid circular imports
    from app.cli import workflow as workflow_cmd
    from app.cli import run as run_cmd
    from app.cli import approval as approval_cmd

    afpy.add_command(workflow_cmd.workflow)
    afpy.add_command(run_cmd.run)
    afpy.add_command(approval_cmd.approval)


# Register subcommands when this module is loaded.
_register_subcommands()


if __name__ == "__main__":
    afpy()
