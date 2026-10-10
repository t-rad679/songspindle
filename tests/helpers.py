from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path

from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.cli import main
from tinkertune.core.features import Capability


def fake_project(tmp_path: Path, caps: frozenset[Capability] | None = None, providers: bool = True) -> Path:
    root = tmp_path / "proj"
    (root / "state").mkdir(parents=True)
    caps = frozenset(Capability) if caps is None else caps
    b = FakeBackend(path=root / "state" / "fake.json", capabilities=caps)
    b.setup(LibrarySpec("Test Library", None))
    if providers:
        b.open()
        sp = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                    "nouns": ["playlist"], "credentialFile": str(tmp_path / "spotify.json")}, {})
        mx = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                                  "nouns": ["crate", "playlist", "library"], "mixxxlibPath": "mixxxlib",
                                                  "libraryRoot": str(tmp_path / "music"), "beetsConfig": str(tmp_path / "beets.yaml")}, {})
        b.create_config("pair", "world-bass", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist",
                                               "sourceContainerId": "3QxQjPKOLDbjtJRUEe7VLi", "libraryNoun": "crate", "libraryContainerId": "1"},
                        {"sourceProvider": sp, "libraryProvider": mx})
    caps_yaml = "".join(f"  - {c.value}\n" for c in sorted(caps, key=lambda c: c.value))
    (root / "TINKERTUNE.md").write_text(f"---\nbackend: fake\nfake_state: state/fake.json\nfake_capabilities:\n{caps_yaml}---\n")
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
