"""SONGSPINDLE.md — the local library marker (§3). Frontmatter is the tool's; the body is the owner's."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping

import yaml

from songspindle.errors import UsageError

MARKER_NAME = "SONGSPINDLE.md"
BACKENDS = ("trilium", "obsidian", "fake")
_FM = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.DOTALL)


@dataclass(frozen=True)
class Marker:
    backend: str
    library: str | None = None               # Trilium library note id
    etapi_url: str | None = None
    etapi_token_file: str | None = None      # a path, never the token
    # Fix round 2, Finding 1: this field was named `trilium_version` — a real backend
    # product name in a Python identifier that a tightened `tests/test_independence.py`
    # gate now correctly catches flowing into `core/validate.py`/`cli/backend_cmd.py`
    # (both read `.trilium_version` directly). Renamed to the backend-neutral
    # `backend_version` here; every other backend (Obsidian, Fake) also has exactly one
    # version worth recording. The ON-DISK marker key is deliberately NOT renamed in this
    # round — `config/` is the legitimately backend-naming selection layer, and an owner
    # may have a live `SONGSPINDLE.md` on disk today with a `trilium_version:` line that
    # must keep loading. `read_marker`/`frontmatter` below translate between the stable
    # on-disk key and this field; the on-disk key rename itself, with a dual-read fallback
    # for markers written under the old key, is deliberately deferred to cycle 2.
    backend_version: str | None = None
    vault: str | None = None                 # Obsidian
    fake_state: str | None = None            # Fake (tests only): JSON file relative to the marker
    fake_capabilities: tuple[str, ...] | None = None

    def frontmatter(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if v is not None}
        if "fake_capabilities" in d:
            d["fake_capabilities"] = list(d["fake_capabilities"])
        if "backend_version" in d:
            d["trilium_version"] = d.pop("backend_version")   # on-disk key unchanged; see field comment above
        return d


@dataclass(frozen=True)
class FoundMarker:
    path: Path            # the SONGSPINDLE.md that was found
    state_root: Path      # where state/ and reports/ live for it


def user_config_dir(env: Mapping[str, str]) -> Path | None:
    """`$XDG_CONFIG_HOME/songspindle`, else `$HOME/.config/songspindle`, else None. Derived
    from `env` alone (never `os.environ` or `expanduser`) so a caller that passes an
    empty mapping gets no user-level fallback at all — that is what keeps the test-suite
    away from the owner's real marker."""
    base = env.get("XDG_CONFIG_HOME") or (f"{env['HOME']}/.config" if env.get("HOME") else None)
    return Path(base) / "songspindle" if base else None


def user_state_dir(env: Mapping[str, str]) -> Path | None:
    base = env.get("XDG_STATE_HOME") or (f"{env['HOME']}/.local/state" if env.get("HOME") else None)
    return Path(base) / "songspindle" if base else None


def find_marker(cwd: Path, env: Mapping[str, str]) -> FoundMarker | None:
    """§3 step 2: the cwd or nearest ancestor first (a per-directory marker keeps its
    state beside it), then the user-level path (out-of-band fix W6JFGbZAKiOt: nothing
    about the tool is per-project — one library, one Mixxx database, one account)."""
    for d in [cwd, *cwd.parents]:
        p = d / MARKER_NAME
        if p.is_file():
            return FoundMarker(p, d)
    user = user_config_dir(env)
    if user is not None and (user / MARKER_NAME).is_file():
        return FoundMarker(user / MARKER_NAME, user_state_dir(env) or user)
    return None


def read_marker(path: Path) -> Marker:
    m = _FM.match(path.read_text(encoding="utf-8"))
    if not m:
        raise UsageError(f"{path}: no frontmatter; SONGSPINDLE.md must start with a --- block naming `backend`")
    try:
        data = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        raise UsageError(f"{path}: frontmatter is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise UsageError(f"{path}: frontmatter must be a mapping naming `backend`, got {type(data).__name__}")
    backend = data.get("backend")
    if backend not in BACKENDS:
        raise UsageError(f"{path}: backend must be one of {', '.join(BACKENDS)}, got {backend!r}")
    caps = data.get("fake_capabilities")
    return Marker(
        backend=backend, library=_s(data.get("library")), etapi_url=_s(data.get("etapi_url")),
        etapi_token_file=_s(data.get("etapi_token_file")),
        backend_version=_s(data.get("trilium_version")),      # on-disk key unchanged; see the field's own comment
        vault=_s(data.get("vault")), fake_state=_s(data.get("fake_state")),
        fake_capabilities=tuple(str(c) for c in caps) if caps is not None else None,
    )


def _s(v) -> str | None:
    return None if v is None else str(v)


def write_marker(path: Path, marker: Marker, body: str | None = None) -> None:
    """Write the frontmatter; keep the existing body unless `body` is given."""
    existing_body = ""
    if path.exists():
        m = _FM.match(path.read_text(encoding="utf-8"))
        existing_body = m.group(2) if m else path.read_text(encoding="utf-8")
    if body is None:
        body = existing_body
    fm = yaml.safe_dump(marker.frontmatter(), sort_keys=False, default_flow_style=False, allow_unicode=True)
    path.write_text(f"---\n{fm}---\n{body}", encoding="utf-8")
