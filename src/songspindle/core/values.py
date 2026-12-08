"""The §6 attribute schema and the one canonical serialisation per type (§4.2).

Every attribute has a declared type and zone. `canonical()` is applied before
both the hash and the write, so a value read back never differs from what was
written. Provider-scoped id labels (`spotifyTrackId`, `mixxxPath`, …) are not
listed by name — `core/` must not know a provider — they are recognised by shape.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Iterable, Mapping

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.core.records import Memberships


class AttrType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    DATETIME = "datetime"
    BOOLEAN = "boolean"
    RELATION = "relation"


class Zone(str, Enum):
    SYSTEM = "system"
    OWNER = "owner"


@dataclass(frozen=True)
class AttrDef:
    name: str
    type: AttrType
    zone: Zone
    multi: bool = False


S, O = Zone.SYSTEM, Zone.OWNER
T, N, D, DT, B, R = AttrType.TEXT, AttrType.NUMBER, AttrType.DATE, AttrType.DATETIME, AttrType.BOOLEAN, AttrType.RELATION

IDENTITY_LABEL = "identity"
SYSTEM_LABEL = "songspindleSystem"
TYPE_LABEL = "songspindleType"

_CONTAINER_BASE = (
    AttrDef("identity", T, S), AttrDef("provider", T, S), AttrDef("providerRole", T, S), AttrDef("containerNoun", T, S),
    AttrDef("containerId", T, S), AttrDef("containerName", T, S), AttrDef("pair", T, S, multi=True),
    AttrDef("trackCount", N, S), AttrDef("lastFetched", DT, S), AttrDef("snapshotHash", T, S),
)

# Cycle 2 §3.3: the full six-attribute owner zone on every content type. Any non-empty
# value here that the tool never writes confers pruning immunity (§7.3); see
# `immunity_attributes()` below.
_OWNER_ZONE = (
    AttrDef("ownerTag", T, O, multi=True), AttrDef("statusNote", T, O), AttrDef("exclude", B, O),
    AttrDef("excludeReason", T, O), AttrDef("recheckAfter", D, O), AttrDef("ownerRating", N, O),
)

SCHEMA: dict[str, tuple[AttrDef, ...]] = {
    "song": (
        AttrDef("identity", T, S), AttrDef("isrc", T, S), AttrDef("title", T, S), AttrDef("artistNames", T, S, multi=True),
        AttrDef("albumName", T, S), AttrDef("releaseDate", D, S), AttrDef("durationMs", N, S), AttrDef("normKey", T, S),
        AttrDef("bpm", N, S), AttrDef("key", T, S), AttrDef("direction", T, S), AttrDef("pair", T, S, multi=True),
        AttrDef("addedAt", DT, S), AttrDef("containerPosition", N, S), AttrDef("score", N, S), AttrDef("tier", T, S),
        AttrDef("scoreBasis", T, S), AttrDef("scoredAt", DT, S), AttrDef("snapshotHash", T, S), AttrDef("tag", T, S, multi=True),
        AttrDef("status", T, O),
    ) + _OWNER_ZONE,
    "album": (
        AttrDef("identity", T, S), AttrDef("albumName", T, S), AttrDef("albumType", T, S), AttrDef("releaseDate", D, S),
        AttrDef("totalTracks", N, S), AttrDef("knownTracks", N, S), AttrDef("coverUrl", T, S), AttrDef("queuedTracks", N, S),
        AttrDef("playableTracks", N, S),
    ) + _OWNER_ZONE,
    "artist": (
        AttrDef("identity", T, S), AttrDef("artistName", T, S), AttrDef("libraryCount", N, S), AttrDef("affinityPoints", N, S),
        AttrDef("isTopArtist", B, S), AttrDef("queuedCount", N, S),
    ) + _OWNER_ZONE,
    "source_container": _CONTAINER_BASE + (
        AttrDef("distinctIsrcs", N, S), AttrDef("duplicateReleases", N, S), AttrDef("episodesSkipped", N, S),
        AttrDef("localFiles", N, S), AttrDef("oldestAdded", DT, S), AttrDef("newestAdded", DT, S),
    ) + _OWNER_ZONE,
    "library_container": _CONTAINER_BASE + (
        AttrDef("trackRows", N, S), AttrDef("formats", T, S, multi=True), AttrDef("missingBpm", N, S), AttrDef("pathsVerified", N, S),
        AttrDef("pathsMissing", N, S), AttrDef("sourceOnlyCount", N, S), AttrDef("libraryOnlyCount", N, S), AttrDef("overlapCount", N, S),
        # Cycle 2 §3.2: generated-container metadata, written only by `crates apply`
        # (and adoption); `sync` carries them forward (core/plan.py, GENERATION_ATTRIBUTES).
        AttrDef("segments", T, S, multi=True), AttrDef("depth", N, S), AttrDef("members", N, S), AttrDef("missing", N, S),
    ) + _OWNER_ZONE,
    "provider": (
        AttrDef("providerName", T, O), AttrDef("adapter", T, O), AttrDef("roles", T, O, multi=True), AttrDef("nouns", T, O, multi=True),
        AttrDef("credentialFile", T, O), AttrDef("rateLimitPerMinute", N, O), AttrDef("mixxxlibPath", T, O),
        AttrDef("settingsPath", T, O), AttrDef("libraryRoot", T, O), AttrDef("beetsConfig", T, O),
    ),
    "pair": (
        AttrDef("pairId", T, O), AttrDef("enabled", B, O), AttrDef("sourceNoun", T, O), AttrDef("sourceContainerId", T, O),
        AttrDef("libraryNoun", T, O), AttrDef("libraryContainerId", T, O), AttrDef("note", T, O),
    ),
    "tag_mapping": (AttrDef("tagValue", T, O), AttrDef("enabled", B, O)),
    "crate_rule": (
        AttrDef("crateName", T, O), AttrDef("criteria", T, O), AttrDef("matchMode", T, O), AttrDef("enabled", B, O),
        # A rule identifies itself with `ruleId` and names itself with `ruleName`; see
        # CONFIG_KEYS below for why those are two attributes and not one. `ruleMode` and
        # `familyMode` are the mode spellings of `family` and `matchMode`.
        AttrDef("ruleId", T, O), AttrDef("ruleName", T, O), AttrDef("ruleMode", T, O), AttrDef("familyMode", T, O),
        AttrDef("family", T, O), AttrDef("tagPrefix", T, O), AttrDef("minSize", N, O), AttrDef("maxSize", N, O),
        AttrDef("namePattern", T, O, multi=True), AttrDef("tagSeparator", T, O), AttrDef("pathSeparator", T, O),
        AttrDef("members", N, S), AttrDef("missing", N, S),
    ),
    "binding": (AttrDef("kind", T, O), AttrDef("sourceItemId", T, O), AttrDef("libraryItemId", T, O, multi=True), AttrDef("note", T, O)),
}

# Relations per type: name → (multi, membership field or None). The core carries
# memberships as a record (§4.2); config relations are plain note ids.
RELATIONS: dict[str, dict[str, bool]] = {
    "song": {"album": False, "artist": True, "wantedIn": True, "playableIn": True},
    "album": {"albumArtist": True},
    "artist": {},
    "source_container": {"pairedContainer": True},
    "library_container": {"pairedContainer": True, "generatedBy": False},
    "provider": {},
    "pair": {"sourceProvider": False, "libraryProvider": False},
    "tag_mapping": {"container": False, "pair": False},
    "crate_rule": {"generatedCrate": True},
    "binding": {"song": False},
}

# Cycle 2 §3.2 / plan decision D3: system attributes on a library container that `sync`
# cannot compute and must therefore carry forward unchanged from the current record.
GENERATION_ATTRIBUTES = ("segments", "depth", "members", "missing")

# Cycle 2 §7.3: the owner-zone attributes the tool itself writes. `status` is written at
# creation (`missing`) and advanced to `playable` by sync, so it can never prove owner
# authoring and must not confer immunity — otherwise every song is immune forever.
TOOL_WRITTEN_OWNER_ATTRIBUTES = frozenset({"status"})


def immunity_attributes(type_: str) -> tuple[str, ...]:
    """§7.3: Zone.OWNER attributes of `type_` that the tool never writes. Derived, not
    listed, so a future owner attribute is protected the day it appears."""
    return tuple(d.name for d in SCHEMA[type_] if d.zone is Zone.OWNER and d.name not in TOOL_WRITTEN_OWNER_ATTRIBUTES)


def is_set(d: AttrDef, value: Any) -> bool:
    """Plan decision D8: a value counts as owner-set when it is present and not the
    tool's own creation default. `exclude: False` is what `build_plan` writes on every new
    song, so only `True` proves an owner touched it; an empty list or blank text is absent."""
    if value is None:
        return False
    if d.type is B:
        return value is True
    if d.multi:
        return bool([x for x in value if x not in (None, "")])
    if isinstance(value, str):
        return bool(value.strip())
    return True

CONTENT_TYPES = ("album", "artist", "source_container", "library_container", "song")   # every content type (§4.2);
# NOT a creation order — every consumer (`backends/fake.py`, `backends/trilium/backend.py`) uses this only as a
# type-membership filter or an unordered enumeration, never as a creation sequence. An album's own relation
# names its artist(s) at creation, so the actual dependency order is artist before album — see
# `core/plan.py`'s local `_CREATE_ORDER`, which `build_plan` uses for that purpose instead of this tuple.
CONFIG_TYPES = ("provider", "pair", "tag_mapping", "crate_rule", "binding")
CONTAINER_TYPES = ("source_container", "library_container")

# Out-of-band fix `FQXWvRNK3ZMr`: the natural key of each configuration type. A `~name`
# entry is a relation (its target note id is the key part); everything else is a label.
# `config_identity` joins the parts with `|`; `config/records.py` already keys on these.
# A nested tuple is an ALTERNATION: the first part that is present wins, and the key is
# missing only when every alternative is. A crate rule's identity is `ruleId` when set,
# else `crateName` — the two are not synonyms. A family rule generates MANY crates, so
# "the crate name" is not a property of the rule at all: `namePattern` names the crates
# it generates and `ruleId` names the rule that generated them. `crateName` stays the
# one-field shorthand for a simple rule, where rule and crate really are one to one.
CONFIG_KEYS: dict[str, tuple[str | tuple[str, ...], ...]] = {"provider": ("providerName",), "pair": ("pairId",),
                                           "crate_rule": (("ruleId", "crateName"),),
                                           "binding": ("sourceItemId",), "tag_mapping": ("~container", "tagValue")}


def config_identity(type_: str, attributes: Mapping[str, Any], relations: Mapping[str, tuple[str, ...]]) -> str | None:
    """A config record's identity, or None when a key part is missing (a half-filled
    note the owner is still writing; callers fall back to the title for display)."""
    parts: list[str] = []
    for key in CONFIG_KEYS[type_]:
        value = None
        for alt in ((key,) if isinstance(key, str) else key):
            if alt.startswith("~"):
                targets = relations.get(alt[1:], ())
                candidate = targets[0] if targets else None
            else:
                candidate = attributes.get(alt)
            if candidate not in (None, ""):
                value = candidate
                break
        if value in (None, ""):
            return None
        parts.append(str(value))
    return "|".join(parts)

_PROVIDER_ID = re.compile(r"^([a-z][a-z0-9]*)(TrackId|AlbumId|ArtistId|Path)$")
_PROVIDER_ID_MULTI = {"TrackId": True, "AlbumId": False, "ArtistId": True, "Path": True}
_PROVIDER_ID_TYPES = {"song": ("TrackId", "AlbumId", "ArtistId", "Path"), "album": ("AlbumId",), "artist": ("ArtistId",)}


def provider_id_labels(adapter: str) -> tuple[str, ...]:
    return tuple(f"{adapter}{suffix}" for suffix in ("TrackId", "AlbumId", "ArtistId", "Path"))


def is_provider_id_shape(type_: str, name: str) -> bool:
    """A cheap, no-I/O pre-check for a caller that must classify a note's EXISTING
    labels (`backends/fake.py`, `backends/trilium/backend.py`): true iff `name`
    matches the provider-id SHAPE for `type_`, regardless of whether any adapter
    is actually configured. A backend's own `known_adapters` set (Defect C) can
    cost a real read (a live Trilium search, in the Trilium backend's case) —
    this lets a caller skip that read entirely for the overwhelmingly common case
    of a note with no provider-id-shaped label at all, and fetch the real set only
    when a name that might need it is actually present. Never itself consults
    `known_adapters` — a `True` here only means "ask", not "it is system"."""
    if any(d.name == name for d in SCHEMA.get(type_, ())):
        return False
    m = _PROVIDER_ID.match(name)
    return bool(m and m.group(2) in _PROVIDER_ID_TYPES.get(type_, ()))


def attr_def(type_: str, name: str, known_adapters: Iterable[str] | None = None) -> AttrDef | None:
    """Defect C (ownership-zone-audit F4 / task-30 report): the provider-id SHAPE
    match below (`^[a-z][a-z0-9]*(TrackId|AlbumId|ArtistId|Path)$`) cannot by itself
    tell a genuine adapter id (`spotifyTrackId`) from a hand-added owner label that
    merely shares the shape (`myPath`, `coverPath`, `setPath`) — only the caller,
    which alone knows which adapters are actually configured, can. `core/values.py`
    must not learn a provider name itself (the independence gate matches plain
    case-insensitive substrings in both directions — a literal `spotify`/`mixxx`
    here would fail it, correctly), so the accepted set is never hardcoded; it is
    passed in by whoever is classifying a REAL note's labels.

    `known_adapters`, when given (even an empty set), restricts the shape match to
    a prefix that is one of those adapters — a name sharing the shape with no
    configured adapter resolves to `None` (unclassified, i.e. the owner's, same as
    any other name the schema does not know) rather than being guessed system.

    `None` (the default) is the caller-agnostic fallback: it matches by shape
    alone, exactly as before this fix, for every call site that has no
    known-adapter set to give and is out of this task's file scope
    (`core/plan.py`, `cli/setup.py`, `backends/trilium/schema.py` — none of these
    read or remove a note's EXISTING hand-added labels, so the shape-only fallback
    cannot misclassify anything real there). The actual fix lives at the two call
    sites that classify a note's existing, possibly hand-added labels —
    `backends/fake.py`'s `_record`/`_write_attrs` and
    `backends/trilium/backend.py`'s `_record`/`_set_attributes` — which now derive
    the real adapter set from their own `provider` notes and pass it in here."""
    for d in SCHEMA.get(type_, ()):
        if d.name == name:
            return d
    m = _PROVIDER_ID.match(name)
    if m and m.group(2) in _PROVIDER_ID_TYPES.get(type_, ()):
        if known_adapters is not None and m.group(1) not in known_adapters:
            return None
        return AttrDef(name, T, S, multi=_PROVIDER_ID_MULTI[m.group(2)])
    return None


def _num(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"number expected, got {value!r}")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return repr(value) if isinstance(value, float) else str(value)


def _date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    s = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return s + "-01"
    if re.fullmatch(r"\d{4}", s):
        return s + "-01-01"
    raise ValueError(f"date expected (YYYY, YYYY-MM or YYYY-MM-DD), got {value!r}")


def _datetime(value: Any) -> str:
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError as exc:
            raise ValueError(f"datetime expected (ISO 8601), got {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one(d: AttrDef, value: Any) -> str:
    if d.type is N:
        return _num(value)
    if d.type is D:
        return _date(value)
    if d.type is DT:
        return _datetime(value)
    if d.type is B:
        if not isinstance(value, bool):
            raise ValueError(f"boolean expected, got {value!r}")
        return "true" if value else "false"
    return str(value).strip()


def canonical(d: AttrDef, value: Any) -> str | list[str] | None:
    """The one serialisation per declared type. `None` means "absent"."""
    if value is None:
        return None
    if d.multi:
        if isinstance(value, (str, bytes)):
            value = [value]
        items = [_one(d, x) for x in value if x is not None]
        if isinstance(value, (set, frozenset)):
            items = sorted(items)
        return [x for x in items if x != ""]
    out = _one(d, value)
    return None if out == "" else out


# Accepted hand-written spellings for a BOOLEAN label, case-insensitively, plus the
# one value the tool itself ever writes (`canonical()` only ever emits "true"/"false").
# `''` is Trilium's own idiom for a valueless flag label — presence alone means True,
# which is the single most natural way an owner hand-adds a flag like `#exclude`.
# Anything outside these two sets is NOT guessed as False: for a flag that can gate
# destructive action (e.g. a tag mapping's `enabled`) there is no sane default, so an
# unrecognised spelling must raise and be reported via `.unreadable`, never silently
# misread (Ruling: broken content is reported, not guessed).
_BOOL_TRUE = {"", "true", "yes", "1", "on"}
_BOOL_FALSE = {"false", "no", "0", "off"}


def _bool(raw: str) -> bool:
    key = raw.strip().lower()
    if key in _BOOL_TRUE:
        return True
    if key in _BOOL_FALSE:
        return False
    raise ValueError(f"boolean expected (true/false/yes/no/1/0/on/off, or '' for a valueless flag), got {raw!r}")


def parse(d: AttrDef, raw: str | list[str] | None) -> Any:
    if raw is None:
        return None
    if d.multi:
        return [parse(AttrDef(d.name, d.type, d.zone, False), x) for x in (raw if isinstance(raw, list) else [raw])]
    if isinstance(raw, list):
        raw = raw[0] if raw else None
        if raw is None:
            return None
    if d.type is N:
        try:
            return int(raw)
        except ValueError:
            return float(raw)
    if d.type is B:
        return _bool(raw)
    return raw


def canonical_attributes(type_: str, attrs: dict[str, Any]) -> dict[str, str | list[str]]:
    out: dict[str, str | list[str]] = {}
    for name, value in attrs.items():
        d = attr_def(type_, name)
        if d is None:
            raise ValueError(f"{type_} has no attribute {name!r}")
        c = canonical(d, value)
        if c is not None and c != []:
            out[name] = c
    return out


def system_attributes(type_: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in attrs.items() if (d := attr_def(type_, k)) and d.zone is S}


def owner_attributes(type_: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in attrs.items() if (d := attr_def(type_, k)) and d.zone is O}


def system_hash(type_: str, attrs: dict[str, Any], memberships: "Memberships") -> str:
    """Hash of the canonical system attributes and memberships (§4.2 hand-edit detection)."""
    payload = {
        "attributes": canonical_attributes(type_, system_attributes(type_, attrs)),
        "memberships": memberships.as_dict(),
    }
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def definitions(type_: str) -> Iterable[AttrDef]:
    return SCHEMA[type_]
