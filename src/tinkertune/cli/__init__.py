"""Typer application. One module per command; exit-code mapping lives here and nowhere else."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import typer

from tinkertune import __version__
from tinkertune.errors import TinkerTuneError


@dataclass
class Globals:
    trilium: bool = False
    obsidian: bool = False
    pair: str | None = None
    cwd: Path = Path.cwd()


app = typer.Typer(add_completion=False, no_args_is_help=True, rich_markup_mode=None,
                  help="DJ library management on a knowledge-management backend.")


def _version(value: bool) -> None:
    if value:
        typer.echo(f"tinkertune {__version__}")
        raise typer.Exit(0)


@app.callback()
def _root(
    ctx: typer.Context,
    trilium: bool = typer.Option(False, "--trilium", help="use the Trilium backend"),
    obsidian: bool = typer.Option(False, "--obsidian", help="use the Obsidian backend (deferred)"),
    pair: str | None = typer.Option(None, "--pair", help="pair id (default: the only enabled pair)"),
    version: bool = typer.Option(False, "--version", callback=_version, is_eager=True),
) -> None:
    ctx.obj = Globals(trilium=trilium, obsidian=obsidian, pair=pair, cwd=Path.cwd())


def _run(argv: list[str] | None) -> int:
    try:
        app(args=argv, standalone_mode=False)
    except typer.Exit as e:
        return int(e.exit_code)
    except SystemExit as e:  # click usage errors
        return int(e.code or 0)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv if argv is not None else sys.argv[1:])
    except TinkerTuneError as exc:
        print(f"tinkertune: {exc}", file=sys.stderr)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 — anything else is a bug and exit 1
        print(f"tinkertune: internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
