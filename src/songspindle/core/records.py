"""Backend-neutral records (§4.1) and the memberships record (§4.2).

A song's memberships are its album, its artists and the containers it is
wanted in and playable in, named by `Ref` (type + identity), never by a
backend id.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# `_FEAT` is reused (not re-typed) to discriminate a feat. composite from a
# band name in `artist_identity` below; the normalize module itself is a
# verbatim port and must not change.
from songspindle.core.normalize import _FEAT, normalize_artists, normalize_title

WHOLE_LIBRARY_ID = "*"


@dataclass(frozen=True, order=True)
class Ref:
    type: str
    identity: str

    def key(self) -> str:
        return f"{self.type}:{self.identity}"

    @classmethod
    def from_key(cls, key: str) -> "Ref":
        t, _, ident = key.partition(":")
        return cls(t, ident)


LIBRARY_REF = Ref("library", "")


@dataclass(frozen=True)
class Memberships:
    album: Ref | None = None
    artists: tuple[Ref, ...] = ()
    wanted_in: tuple[Ref, ...] = ()
    playable_in: tuple[Ref, ...] = ()
    paired: tuple[Ref, ...] = ()
    generated_by: Ref | None = None               # library_container → crate_rule (Cycle 2 §3.2)
    generated_crates: tuple[Ref, ...] = ()        # crate_rule → library_container (Cycle 2 §3.1)

    def as_dict(self) -> dict[str, Any]:
        # Plan decision D2: the two generation keys are emitted only when set, so the
        # system hash of every note written before Cycle 2 stays byte-identical.
        d: dict[str, Any] = {
            "album": self.album.key() if self.album else None,
            "artists": [r.key() for r in self.artists],
            "wanted_in": [r.key() for r in self.wanted_in],
            "playable_in": [r.key() for r in self.playable_in],
            "paired": [r.key() for r in self.paired],
        }
        if self.generated_by:
            d["generated_by"] = self.generated_by.key()
        if self.generated_crates:
            d["generated_crates"] = [r.key() for r in self.generated_crates]
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Memberships":
        return cls(
            album=Ref.from_key(d["album"]) if d.get("album") else None,
            artists=tuple(Ref.from_key(k) for k in d.get("artists", [])),
            wanted_in=tuple(Ref.from_key(k) for k in d.get("wanted_in", [])),
            playable_in=tuple(Ref.from_key(k) for k in d.get("playable_in", [])),
            paired=tuple(Ref.from_key(k) for k in d.get("paired", [])),
            generated_by=Ref.from_key(d["generated_by"]) if d.get("generated_by") else None,
            generated_crates=tuple(Ref.from_key(k) for k in d.get("generated_crates", [])),
        )

    def targets(self) -> tuple[Ref, ...]:
        out: list[Ref] = []
        if self.album:
            out.append(self.album)
        out.extend(self.artists)
        out.extend(self.wanted_in)
        out.extend(self.playable_in)
        out.extend(self.paired)
        if self.generated_by:
            out.append(self.generated_by)
        out.extend(self.generated_crates)
        return tuple(dict.fromkeys(out))

    # Relation name per field, in the order the §6 tables list them. The sole
    # source of truth for the field → relation-name mapping; `by_relation()`
    # is derived from it below so the two cannot drift apart.
    FIELDS = (("album", "album"), ("artists", "artist"), ("wanted_in", "wantedIn"), ("playable_in", "playableIn"),
              ("paired", "pairedContainer"), ("generated_by", "generatedBy"), ("generated_crates", "generatedCrate"))

    def by_relation(self) -> dict[str, tuple[Ref, ...]]:
        """Relation name → targets, for backends to render. Derived from FIELDS."""
        out: dict[str, tuple[Ref, ...]] = {}
        for attr_name, relation_name in self.FIELDS:
            value = getattr(self, attr_name)
            out[relation_name] = value if isinstance(value, tuple) else ((value,) if value else ())
        return out


@dataclass
class Record:
    """One note as the core sees it: typed attributes (parsed), memberships, backend id."""
    type: str
    identity: str
    note_id: str | None
    title: str
    attributes: dict[str, Any]
    memberships: Memberships = field(default_factory=Memberships)
    relations: dict[str, tuple[str, ...]] = field(default_factory=dict)   # config relations: name → target note ids
    system_children: dict[str, str] = field(default_factory=dict)         # "Sync details" / "Links" → note id
    inheritable_labels: tuple[str, ...] = ()                                # for validate (§5.2)
    has_template: bool = True                                               # for validate (§9.5)
    # Names of attributes present on the note but not parseable to their SCHEMA type
    # (e.g. an owner hand-typed "thirty" into a number label, §4.2/§6.2) — omitted
    # from `attributes` rather than silently dropped, so `validate` (Task 21) and the
    # owner can be told which attribute on which note. A broken *backend* raises; a
    # broken *note content* is reported here (Ruling 49).
    unreadable: tuple[str, ...] = ()

    @property
    def ref(self) -> Ref:
        return Ref(self.type, self.identity)


def _norm_name(name: str) -> str:
    return normalize_title(name, ())


def song_identity(isrc: str | None, provider: str, item_id: str) -> str:
    return f"isrc:{isrc}" if isrc else f"{provider}:{item_id}"


def album_identity(provider: str, album_id: str | None, name: str) -> str:
    return f"{provider}:{album_id}" if album_id else f"name:{_norm_name(name)}"


def artist_identity(provider: str, artist_id: str | None, name: str) -> str:
    if artist_id:
        return f"{provider}:{artist_id}"
    if _FEAT.search(name):
        # A feat. clause means the caller handed us a composite of distinct
        # artists (spec §6.1: "feat. splitter applied at creation so one
        # artist is one note") — unlike a comma/&/x/and band name, which must
        # collapse to one identity. Collapsing a feat. composite here would
        # silently drop an artist, so refuse instead: the caller must split
        # the name first.
        raise ValueError(
            f"artist_identity got a feat. composite {name!r}; split it into separate artist "
            "names before calling artist_identity — one artist, one note"
        )
    parts = sorted(normalize_artists(name))
    return "name:" + ("".join(parts) if len(parts) == 1 else _norm_name(name))


def container_identity(provider: str, noun: str, container_id: str) -> str:
    """R29: a container IS `(provider, noun, container_id)`; this renders that triple.

    The noun is not decoration. Mixxx exposes `crate`, `playlist` and `library`
    (`providers/mixxx.py:19`) and crates and playlists have independent integer primary
    keys, so `provider:container_id` alone lets two genuinely different containers claim
    one identity. The sole definition of the notation lives here: two independent
    definitions is how the superseded-identity duplicates (retired M15) happened.
    """
    return f"{provider}:{noun}:{container_id}"
