"""Backend construction from a Selection. The only module that names every backend."""
from __future__ import annotations

from pathlib import Path

from songspindle.backends.interface import StorageBackend
from songspindle.config.selection import Selection
from songspindle.core.features import Capability
from songspindle.errors import UsageError


def make_backend(sel: Selection) -> StorageBackend:
    if sel.backend == "fake":
        from songspindle.backends.fake import FakeBackend
        m = sel.marker
        path = (sel.root / m.fake_state) if (m and m.fake_state) else None
        caps = frozenset(Capability(c) for c in m.fake_capabilities) if (m and m.fake_capabilities is not None) else frozenset(Capability)
        return FakeBackend(path=path, capabilities=caps)
    if sel.backend == "trilium":
        from songspindle.backends.trilium.backend import TriliumBackend, read_token
        token = sel.etapi_token or read_token(sel.etapi_token_file)
        return TriliumBackend(sel.etapi_url, token, sel.library_id)
    raise UsageError(f"backend {sel.backend!r} is not available")


def probe_default(url: str, token: str) -> list[tuple[str, str]]:
    """§3 step 3: libraries labelled #songspindleLibrary at the default ETAPI url, within two seconds."""
    from songspindle.backends.trilium.etapi import EtapiClient
    client = EtapiClient(url, token, timeout=2.0)
    return [(n["noteId"], n["title"]) for n in client.search("#songspindleLibrary", fast=True)]
