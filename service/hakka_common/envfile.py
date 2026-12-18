"""Explicit env-file loading for the V2 entry points (ADR-0006).

Only a file named on the command line is read. A named file that is missing is
an error, never a silent fallback, and variables already in the environment win.
"""
import os
from pathlib import Path

from dotenv import dotenv_values


def load_env_file(path: str | None, environ=os.environ) -> None:
    """Add the file's values to ``environ`` without overriding values already set."""
    if not path:
        return
    if not Path(path).is_file():
        raise RuntimeError(f"env file not found: {path}")
    for key, value in dotenv_values(path).items():
        if value is not None:
            environ.setdefault(key, value)
