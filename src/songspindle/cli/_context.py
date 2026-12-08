"""Open the library the way every command does: select → open → gate features → load config → locks."""
from __future__ import annotations

import contextlib
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import typer

from songspindle.backends import registry
from songspindle.backends.interface import Library, StorageBackend
from songspindle.config.marker import Marker
from songspindle.config.records import LibraryConfig, load_config
from songspindle.config.selection import Flags, Selection, select
from songspindle.core import features as F
from songspindle.state.index import Index
from songspindle.state.lock import ProcessLock
from songspindle.state.paths import StatePaths

LOCK_TTL = 3600
WRITING_COMMANDS = ("sync", "fetch", "link", "transition", "crates", "prune")


def default_holder() -> str:
    return os.environ.get("SONGSPINDLE_HOLDER") or f"{socket.gethostname()}:{os.getpid()}"


@dataclass
class Session:
    selection: Selection
    marker: Marker | None
    backend: StorageBackend
    library: Library
    config: LibraryConfig
    paths: StatePaths | None
    index: Index | None
    holder: str

    def renew_lock(self) -> None:
        """Cycle 2 §2.5: re-take the backend lock for this holder so a long apply never
        outlives the 1-hour TTL mid-run. The local O_EXCL lock has no TTL to renew."""
        self.backend.lock(self.holder, LOCK_TTL)

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Both locks (§5.4, §8): the local file and the #songspindleLock label."""
        assert self.paths is not None, "a writing command always has a marker (§3)"
        with ProcessLock(self.paths.lock_path):
            self.backend.lock(self.holder, LOCK_TTL)
            try:
                yield
            finally:
                self.backend.unlock(self.holder)


def open_session(ctx: typer.Context, *, writing: bool, features: tuple[str, ...] = (), need_config: bool = True,
                 allow_none: bool = False, load_index: bool = True, repairing: bool = False) -> Session | None:
    g = ctx.obj
    # NOTE: call through the `registry` module object, not a name imported by
    # value, so a test's `monkeypatch.setattr(registry, "probe_default", ...)`
    # is actually honoured here. `from songspindle.backends.registry import
    # probe_default` would bind this module's own name to the original
    # function object at import time; patching the attribute on
    # `songspindle.backends.registry` afterwards would then have no effect on
    # that already-bound name, and a test exercising "no default Trilium"
    # would silently fall through to the *real* `probe_default`, making a
    # live network call to localhost:8080/etapi — exactly what §14 and the
    # global constraints forbid in tests (fixtures, never live APIs).
    sel = select(Flags(trilium=g.trilium, obsidian=g.obsidian), g.cwd, os.environ, registry.probe_default,
                writing=writing, allow_none=allow_none)
    if sel.backend is None:
        # Task 24 fix: `allow_none=True` is `setup`'s own seam — it needs to inspect
        # "the selection ended at step 4" and then drive step 4 itself (offer to
        # create a library), which an unconditional `typer.Exit(0)` here made
        # impossible: `typer.Exit` propagates through Click's `standalone_mode` and
        # terminates the command before any caller-side branching could run. Every
        # other caller still passes `allow_none=False` (the default) and keeps the
        # original behaviour exactly — only the `allow_none=True` path now returns
        # `None` instead of raising, so the comment below is finally true, for this
        # and any future caller that needs the same thing.
        if allow_none:
            return None
        raise typer.Exit(0)  # only setup asks for allow_none and handles step 4 itself
    backend = registry.make_backend(sel)
    # `repairing` belongs to `setup --refresh-views` alone (see `_build_library`):
    # the repair has to open the very library every other command refuses.
    library = backend.open(repairing=repairing)
    F.check(features, library.capabilities)
    config = load_config(backend) if need_config else LibraryConfig()
    paths = StatePaths(sel.root, sel.state_root) if sel.root else None
    if paths is None:
        index = None
    elif load_index:
        index = Index.load(paths.index_path)
    else:
        # Task 24 fix: `index rebuild` is the documented remedy for a corrupt
        # `state/index.json` (`Index.load`'s own error message points here), so it
        # must not itself go through `Index.load` and re-raise the very error it
        # exists to fix. `load_index=False` gives the caller a fresh, empty `Index`
        # bound to the same path instead — safe only for a caller about to
        # reconstruct and overwrite every entry from the backend, never for one that
        # needs the previous content (sync, validate).
        index = Index(paths.index_path)
    return Session(sel, sel.marker, backend, library, config, paths, index, default_holder())


def effective_pair(ctx: typer.Context, pair: str | None) -> str | None:
    """The pair id this invocation asked for, from the subcommand's own `--pair` or the
    root command's. `--pair` began as a root flag only, so `songspindle sync --pair x` —
    the spelling everyone reaches for — failed as an unknown option. Accepting it in both
    places means every subcommand needs this same fallback, so it is written once."""
    return pair or (ctx.obj.pair if ctx.obj else None)
