"""Typer application. One module per command; exit-code mapping lives here and nowhere else."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import typer

from songspindle import __version__
from songspindle.errors import SongSpindleError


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
        typer.echo(f"songspindle {__version__}")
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
    # standalone_mode=True (the default) lets typer/click handle its own parsing
    # errors (unknown option, missing argument, bare invocation with
    # no_args_is_help): it prints the usage/help text itself and raises
    # SystemExit with the right §10 usage code (2), which we map below. typer
    # 0.27 vendors click privately as `typer._click` — there is no public
    # `click` distribution in this environment, so we do not try to catch its
    # exception classes by name here; standalone mode handles them for us.
    # A SongSpindleError raised inside a command still propagates out of this
    # call untouched, for main() to map to its own exit_code.
    try:
        app(args=argv, standalone_mode=True)
    except SystemExit as e:
        return int(e.code or 0)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv if argv is not None else sys.argv[1:])
    except SongSpindleError as exc:
        print(f"songspindle: {exc}", file=sys.stderr)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 — anything else is a bug and exit 1
        print(f"songspindle: internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

from songspindle.cli.backend_cmd import backend as _backend_cmd   # noqa: E402
from songspindle.cli.unlock import unlock as _unlock_cmd           # noqa: E402
app.command("backend")(_backend_cmd)
app.command("unlock")(_unlock_cmd)
from songspindle.cli.fetch import fetch as _fetch_cmd   # noqa: E402
app.command("fetch")(_fetch_cmd)
from songspindle.cli.status import status as _status_cmd   # noqa: E402
app.command("status")(_status_cmd)
from songspindle.cli.sync import sync as _sync_cmd   # noqa: E402
app.command("sync")(_sync_cmd)
from songspindle.cli.validate import validate as _validate_cmd   # noqa: E402
app.command("validate")(_validate_cmd)
from songspindle.cli.setup import setup as _setup_cmd   # noqa: E402
app.command("setup", context_settings={"allow_extra_args": True, "ignore_unknown_options": True})(_setup_cmd)
from songspindle.cli.index_cmd import index_app as _index_app   # noqa: E402
app.add_typer(_index_app, name="index")
from songspindle.cli.test_cmd import test as _test_cmd   # noqa: E402
app.command("test", context_settings={"ignore_unknown_options": True})(_test_cmd)
from songspindle.cli.queue import queue as _queue_cmd   # noqa: E402
app.command("queue")(_queue_cmd)
from songspindle.cli.link import link_app as _link_app   # noqa: E402
app.add_typer(_link_app, name="link")
from songspindle.cli.transition import transition as _transition_cmd   # noqa: E402
app.command("transition")(_transition_cmd)
from songspindle.cli.crates import crates_app as _crates_app   # noqa: E402
app.add_typer(_crates_app, name="crates")
from songspindle.cli.prune import prune_app as _prune_app   # noqa: E402
app.add_typer(_prune_app, name="prune")
from songspindle.cli.reidentify import reidentify_app as _reidentify_app   # noqa: E402
app.add_typer(_reidentify_app, name="reidentify")
from songspindle.cli.prefs import prefs_app as _prefs_app   # noqa: E402
app.add_typer(_prefs_app, name="prefs")
