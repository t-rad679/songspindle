from __future__ import annotations

import contextlib
import io
import os
import socket
import subprocess
from pathlib import Path

from songspindle.backends.fake import FakeBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.cli import main
from songspindle.core.features import Capability


def fake_project(tmp_path: Path, caps: frozenset[Capability] | None = None, providers: bool = True) -> Path:
    root = tmp_path / "proj"
    (root / "state").mkdir(parents=True)
    caps = frozenset(Capability) if caps is None else caps
    b = FakeBackend(path=root / "state" / "fake.json", capabilities=caps)
    b.setup(LibrarySpec("Test Library", None))
    if providers:
        b.open()
        sp = b.create_config("provider", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                    "nouns": ["playlist"], "credentialFile": str(tmp_path / "spotify.json")}, {})
        mx = b.create_config("provider", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                                  "nouns": ["crate", "playlist", "library"], "mixxxlibPath": "mixxxlib",
                                                  "libraryRoot": str(tmp_path / "music"), "beetsConfig": str(tmp_path / "beets.yaml")}, {})
        b.create_config("pair", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist",
                                               "sourceContainerId": "3QxQjPKOLDbjtJRUEe7VLi", "libraryNoun": "crate", "libraryContainerId": "1"},
                        {"sourceProvider": sp, "libraryProvider": mx})
    caps_yaml = "".join(f"  - {c.value}\n" for c in sorted(caps, key=lambda c: c.value))
    (root / "SONGSPINDLE.md").write_text(f"---\nbackend: fake\nfake_state: state/fake.json\nfake_capabilities:\n{caps_yaml}---\n")
    return root


def run(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    old = os.getcwd()
    os.chdir(cwd)
    saved = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
    finally:
        os.chdir(old)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return code, out.getvalue(), err.getvalue()


def foreign_holder(pid: int = 7) -> str:
    """A lock holder `interface.holder_is_dead` must always call undecidable.

    Lock tests need a holder that is *not* this process and whose liveness cannot be
    determined, so the TTL stays the only thing deciding the lock. A literal
    `"desktop:7"` is not that: `desktop` is the real hostname of one of this project's
    two machines, and pid 7 there is a live kernel thread — so the same assertion read
    "foreign, undecidable" on one box and "same host, alive" on the other, and a dead
    pid 7 would have flipped it a third way. Deriving the hostname from this machine's
    guarantees it can never be this machine's."""
    return f"not-{socket.gethostname()}:{pid}"


def dead_local_holder() -> str:
    """A holder on THIS host whose process provably no longer exists — the orphan a
    hard-killed command leaves behind. Spawn and reap rather than hard-coding a large
    pid, which is flaky where `pid_max` is high (same reasoning as
    `test_state.test_process_lock_dead_pid_reclaimed_within_the_hour`)."""
    proc = subprocess.Popen(["true"])
    proc.wait()
    return f"{socket.gethostname()}:{proc.pid}"


def bandcamp_page(artist: str, album: str, tracks: list[tuple[str, float]], price: float | None = 7.0) -> str:
    """A trimmed Bandcamp album page: the schema.org currency block and the `data-tralbum`
    blob `core/storepage.py` reads. `tracks` are `(title, seconds)`. `price=None` leaves
    every price field out, so the release reads and the price does not."""
    import html
    import json
    current: dict = {"title": album}
    if price is not None:
        current.update({"minimum_price": price, "set_price": price, "is_set_price": True})
    info = [{"title": t, "duration": d, **({"price": 1.0} if price is not None else {})} for t, d in tracks]
    blob = json.dumps({"artist": artist, "item_type": "album", "current": current, "trackinfo": info})
    return ('<script type="application/ld+json">{"offers":{"priceCurrency":"USD"}}</script>'
            '<div data-tralbum="%s"></div>' % html.escape(blob, quote=True))
