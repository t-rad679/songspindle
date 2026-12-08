"""Backend selection, §3: flags → marker → default Trilium probe → nothing. First match wins."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from songspindle.config.marker import Marker, find_marker, read_marker
from songspindle.errors import BackendUnreachable, CapabilityUnsupported, NoLibraryError, UsageError

DEFAULT_ETAPI_URL = "http://localhost:8080/etapi"
DEFAULT_TOKEN_FILE = Path("~/.config/songspindle/etapi-token").expanduser()
TOKEN_ENV = "SONGSPINDLE_ETAPI_TOKEN"
URL_ENV = "SONGSPINDLE_ETAPI_URL"
NO_MARKER_MESSAGE = "no SONGSPINDLE.md here or in ~/.config/songspindle; run `songspindle setup --write-marker <noteId>`"

Probe = Callable[[str, str], list[tuple[str, str]]]


@dataclass(frozen=True)
class Flags:
    trilium: bool = False
    obsidian: bool = False


@dataclass(frozen=True)
class Selection:
    step: int                      # 1..4
    backend: str | None            # trilium | fake | None (step 4 with allow_none)
    root: Path | None              # directory holding SONGSPINDLE.md, None at step 3/4
    marker: Marker | None
    library_id: str | None
    etapi_url: str | None
    etapi_token_file: str | None   # path; None when the token came from the environment
    etapi_token: str | None        # only set at step 3 (from env or default file)
    state_root: Path | None = None  # where state/ and reports/ live; equals root for a per-directory marker


def default_url(env: Mapping[str, str]) -> str:
    """The ETAPI URL to use when no marker names one: `$SONGSPINDLE_ETAPI_URL`, else
    `DEFAULT_ETAPI_URL`.

    §3 describes `etapi_url` as varying by machine -- "`http://localhost:8080/etapi`
    while Trilium runs on this machine and the sync server's URL once it moves to the
    desktop" -- but only step 2 could express that, because it reads the URL out of
    the marker. Step 3 probed the constant, so on any host whose Trilium is not on
    8080 the marker-less path could never find a library, and §3's promise that step 3
    "serves read-only commands and `setup`" was unreachable there. The token already
    had `$SONGSPINDLE_ETAPI_TOKEN`; this is the missing half of that pair."""
    return (env.get(URL_ENV) or "").strip() or DEFAULT_ETAPI_URL


def default_token(env: Mapping[str, str]) -> str | None:
    if env.get(TOKEN_ENV):
        return env[TOKEN_ENV].strip()
    if DEFAULT_TOKEN_FILE.is_file():
        return DEFAULT_TOKEN_FILE.read_text(encoding="utf-8").strip() or None
    return None


def select(flags: Flags, cwd: Path, env: Mapping[str, str], probe: Probe, writing: bool, allow_none: bool = False) -> Selection:
    if flags.trilium and flags.obsidian:
        raise UsageError("--trilium and --obsidian are mutually exclusive")
    if flags.obsidian:
        raise CapabilityUnsupported("backend.obsidian", "obsidian backend (deferred to a later cycle)")
    step = 1 if flags.trilium else 2
    found = find_marker(cwd, env)
    if found is not None:
        m = read_marker(found.path)
        if flags.trilium and m.backend not in ("trilium", "fake"):
            raise UsageError(f"--trilium given but {found.path} names backend {m.backend!r}")
        return Selection(step, m.backend, found.path.parent, m, m.library, m.etapi_url, m.etapi_token_file, None, found.state_root)
    # §3: step 3 serves read-only commands and `setup` only. A writing command
    # without a marker is never probed — it exits 3 immediately, verbatim.
    if writing:
        raise NoLibraryError(NO_MARKER_MESSAGE)
    # step 3: the default Trilium
    token = default_token(env)
    url = default_url(env)
    candidates: list[tuple[str, str]] = []
    if token:
        try:
            candidates = probe(url, token)
        except BackendUnreachable:
            candidates = []
    if candidates:
        if len(candidates) > 1:
            raise NoLibraryError("several SongSpindle libraries are labelled #songspindleLibrary; pass one with `setup --write-marker`:",
                                 choices=tuple(f"{nid}: {title}" for nid, title in candidates))
        nid, _ = candidates[0]
        return Selection(3, "trilium", None, None, nid, url, str(DEFAULT_TOKEN_FILE) if not env.get(TOKEN_ENV) else None, token)
    if allow_none:
        return Selection(4, None, None, None, None, None, None, token)
    raise NoLibraryError("no SongSpindle library found: no SONGSPINDLE.md here or in ~/.config/songspindle and no "
                         f"#songspindleLibrary note reachable at {url}; set up Trilium or an Obsidian vault with "
                         "`songspindle setup`",
                         choices=("set up Trilium", "set up an Obsidian vault"))
