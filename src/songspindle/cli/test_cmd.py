"""`songspindle test [pytest args]`: run the package's own test suite in a subprocess."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import typer


def test(ctx: typer.Context, args: list[str] = typer.Argument(None, help="extra pytest args")) -> None:
    """Run `pytest` for `tests/` (next to `src/`, three parents up from this file) in a
    subprocess and exit with its code."""
    tests_dir = Path(__file__).resolve().parents[3] / "tests"
    code = subprocess.call([sys.executable, "-m", "pytest", str(tests_dir), *(args or [])])
    raise typer.Exit(code)
