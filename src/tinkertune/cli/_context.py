"""Open the library the way every command does: select → open → gate features → load config → locks."""
from __future__ import annotations

import contextlib
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import typer

from tinkertune.backends import registry
from tinkertune.backends.interface import Library, StorageBackend
from tinkertune.config.marker import Marker
from tinkertune.config.records import LibraryConfig, load_config
from tinkertune.config.selection import Flags, Selection, select
from tinkertune.core import features as F
from tinkertune.state.index import Index
from tinkertune.state.lock import ProcessLock
from tinkertune.state.paths import StatePaths

LOCK_TTL = 3600
WRITING_COMMANDS = ("sync", "fetch", "link", "transition")


def default_holder() -> str:
    return os.environ.get("TINKERTUNE_HOLDER") or f"{socket.gethostname()}:{os.getpid()}"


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

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Both locks (§5.4, §8): the local file and the #tinkertuneLock label."""
        assert self.paths is not None, "a writing command always has a marker (§3)"
        with ProcessLock(self.paths.lock_path):
            self.backend.lock(self.holder, LOCK_TTL)
            try:
                yield
            finally:
                self.backend.unlock(self.holder)


def open_session(ctx: typer.Context, *, writing: bool, features: tuple[str, ...] = (), need_config: bool = True,
                 allow_none: bool = False) -> Session:
    g = ctx.obj
    # NOTE: call through the `registry` module object, not a name imported by
    # value, so a test's `monkeypatch.setattr(registry, "probe_default", ...)`
    # is actually honoured here. `from tinkertune.backends.registry import
    # probe_default` would bind this module's own name to the original
    # function object at import time; patching the attribute on
    # `tinkertune.backends.registry` afterwards would then have no effect on
    # that already-bound name, and a test exercising "no default Trilium"
    # would silently fall through to the *real* `probe_default`, making a
    # live network call to localhost:8080/etapi — exactly what §14 and the
    # global constraints forbid in tests (fixtures, never live APIs).
    sel = select(Flags(trilium=g.trilium, obsidian=g.obsidian), g.cwd, os.environ, registry.probe_default,
                writing=writing, allow_none=allow_none)
    if sel.backend is None:
        raise typer.Exit(0)  # only setup asks for allow_none and handles step 4 itself
    backend = registry.make_backend(sel)
    library = backend.open()
    F.check(features, library.capabilities)
    config = load_config(backend) if need_config else LibraryConfig()
    paths = StatePaths(sel.root) if sel.root else None
    index = Index.load(paths.index_path) if paths else None
    return Session(sel, sel.marker, backend, library, config, paths, index, default_holder())
