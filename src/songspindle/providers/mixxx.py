"""Mixxx adapter, library role, over the mixxxlib executable (§7.3). Never opens mixxxdb.sqlite."""
from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable

from songspindle.config.records import ProviderConfig
from songspindle.errors import LockedError, ProviderError
from songspindle.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, MutationFailed, MutationOutcome, Snapshot

WHOLE_LIBRARY = "*"
WHOLE_LIBRARY_NAME = "Mixxx library"
EXIT_NAMES = {1: "internal", 2: "usage", 3: "not_found", 4: "validation", 5: "mixxx_running", 6: "schema_unsupported",
              7: "database", 8: "confirmation_required", 9: "tag_error", 10: "unhealthy"}
# mixxxlib commands that require --yes (exit 8 confirmation_required without it).
_NEEDS_YES = frozenset({("crate", "set-tracks")})
CAPS = AdapterCapabilities(roles=frozenset({"library"}), nouns=frozenset({"crate", "playlist", "library"}),
                           signals=frozenset({"artist_affinity"}), writable_membership=True)   # Cycle 2: crate create / set-tracks


def _truncate(value: Any, limit: int = 200) -> str:
    """repr() a diagnostic value for an error message, capped so a huge malformed
    payload cannot flood the owner's terminal or log."""
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "...(truncated)"


def _iso_z(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_YEAR_RE = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?")


def _raw_year(value: Any) -> str | None:
    """Degrade an unparseable `year` raw ID3 tag to `None` rather than letting
    it reach `core.values._date` as an album `releaseDate` (final-review.md
    HIGH 2) — mirrors `_iso_z` above. mixxxlib declares `year` a plain string
    (it IS the raw tag, confirmed by `tests/fixtures/mixxxlib/track-list.json`:
    `"year": "2025"`/`null`); a tag editor or a corrupt file can leave
    anything in it ('199?', '', 'N/A'), and that is broken CONTENT, not a
    broken dependency, so it degrades rather than aborting `apply`."""
    if value is None:
        return None
    s = str(value).strip()
    return s if _YEAR_RE.fullmatch(s) else None


def _raw_number(value: Any) -> float | int | None:
    """Degrade an unparseable numeric raw tag (`bpm`, or a corrupt `duration`
    from the audio analysis) to `None` rather than letting it reach
    `core.values._num` as a `bpm`/`durationMs` NUMBER attribute
    (final-review.md HIGH 2) — mirrors `_iso_z` above. `bool` is excluded even
    though it is an `int` subclass in Python: a boolean is never a legitimate
    bpm/duration reading."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


# Mixxx stores a track's key twice, and only one of the two is usable here.
# `library.key_id` is the ChromaticKey enum (mixxx src/track/keyutils.h): 0 is
# the invalid/no-key slot, 1-12 the major keys ascending by semitone from C,
# 13-24 the minor keys ascending from Cm. It is notation-independent.
# `library.key` is a text rendering, and `KeyFactory::makeBasicKeys` builds it
# with `KeyNotation::ID3v2` hardcoded (mixxx src/track/keyfactory.cpp), so it
# is *always* traditional notation — the owner's `KeyNotation` preference only
# changes what the Mixxx GUI draws and never touches either column. Reading
# the text was therefore guaranteed to yield keys `core.criteria` cannot
# evaluate, whatever the owner set; the enum is the only notation-independent
# value there is, so we read that and render Camelot ourselves.
#
# Camelot is the circle of fifths, so each enum slot has exactly one answer.
# Spelled out as a table rather than computed, because a table can be checked
# against the wheel by eye: C major is 8B, its relative minor Am is 8A, and
# each step up the table's major row is a fifth.
_CAMELOT_BY_KEY_ID = (
    None,                                                                        # 0: invalid / no key
    "8B", "3B", "10B", "5B", "12B", "7B", "2B", "9B", "4B", "11B", "6B", "1B",    # 1-12:  C  Db D  Eb E  F  Gb G  Ab A  Bb B
    "5A", "12A", "7A", "2A", "9A", "4A", "11A", "6A", "1A", "8A", "3A", "10A",    # 13-24: Cm C#m Dm Ebm Em Fm F#m Gm G#m Am Bbm Bm
)


def _camelot_key(key: Any) -> str | None:
    """A track's key in Camelot notation, from Mixxx's `key_id` enum.

    Falls back to the stored text when there is no usable id: Mixxx keeps key
    text it could not parse and leaves `key_id` at the invalid 0 slot
    (`KeyFactory::makeBasicKeysKeepText`), and that text is then the only
    record of the owner's value. `validate` reports such a leftover as a
    `library-key-notation` warning; guessing at it here would be worse than
    carrying it through unchanged."""
    if not isinstance(key, dict):
        return str(key) if key else None        # a bare string, should mixxxlib ever emit one
    key_id = key.get("id")
    # `bool` is excluded even though it is an `int` subclass in Python, the
    # same guard `_raw_number` applies: a boolean is never a key_id.
    if isinstance(key_id, int) and not isinstance(key_id, bool) and 0 < key_id < len(_CAMELOT_BY_KEY_ID):
        return _CAMELOT_BY_KEY_ID[key_id]
    text = key.get("text")
    return str(text) if text else None


def _tag_warning(track_id: str, path: str, field: str, raw: Any) -> dict[str, Any]:
    return {"code": "malformed_tag",
            "message": f"track {track_id} ({path}): {field} tag {_truncate(raw)} could not be parsed; dropped",
            "details": {"track_id": track_id, "path": path, "field": field, "value": _truncate(raw)}}


class MixxxAdapter(Adapter):
    def __init__(self, provider: ProviderConfig, role: str, run: Callable[..., Any] = subprocess.run):
        super().__init__(provider, role)
        self._run = run
        self._exists = os.path.exists
        self._info: dict | None = None

    def describe(self) -> AdapterCapabilities:
        return CAPS

    # ── subprocess ──
    def _call(self, *cmd: str) -> dict[str, Any]:
        argv = [self.provider.mixxxlib_path]
        if self.provider.settings_path:
            argv += ["--settings-path", self.provider.settings_path]
        argv += [*cmd, "--json"]
        self.request_count += 1
        label = " ".join(cmd)
        try:
            p = self._run(argv, capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise ProviderError(f"mixxxlib executable not found at {self.provider.mixxxlib_path!r} (set mixxxlibPath on the provider note)") from exc
        if p.returncode != 0:
            name = EXIT_NAMES.get(p.returncode, "unknown")
            message = (p.stderr or "").strip()
            # Fix round 1, Fix 1: mixxxlib's own stderr envelope is provider
            # data crossing a trust boundary, not something we can assume is
            # well-formed (Ruling 49, Ruling 68 established the same principle
            # for backend note content and snapshot files: broken content is
            # reported, not raised raw). `json.loads` can legally return a
            # list, a number, or anything else JSON allows, so every `.get()`
            # below is guarded by an `isinstance` check instead of assumed.
            try:
                err_env = json.loads(p.stderr) if p.stderr else None
            except ValueError:
                err_env = None
            if isinstance(err_env, dict):
                err = err_env.get("error")
                if isinstance(err, dict):
                    message = err.get("message") or message
            if p.returncode == 5:
                # Ruling R24 (final review M12): mixxxlib's exit 5 means Mixxx is running,
                # which §6.3 ("exit 5 relayed from mixxxlib") and §9.3 ("5 = Locked / Mixxx
                # running") both map to exit 5 — `LockedError`, not a generic provider error.
                raise LockedError(f"close Mixxx and retry (mixxxlib exit 5: mixxx_running: {message})",
                                  choices=("quit Mixxx and re-run the command",))
            raise ProviderError(f"mixxxlib exit {p.returncode}: {name}: {message}")
        env = self._parse_envelope(p.stdout, label)
        ok = env.get("ok")
        if ok is False:
            raise ProviderError(f"mixxxlib reported failure for {label}: {env}")
        if ok is not True:
            raise ProviderError(f"mixxxlib envelope for {label} has no boolean 'ok' field "
                                 f"(this is a mixxxlib bug; report it): {_truncate(env)}")
        if "data" not in env:
            raise ProviderError(f"mixxxlib envelope for {label} says ok=true but has no 'data' field "
                                 f"(this is a mixxxlib bug; report it): {_truncate(env)}")
        return env

    @staticmethod
    def _parse_envelope(text: str, label: str) -> dict[str, Any]:
        """Fix round 1, Fix 1: parse-and-shape-check `mixxxlib`'s stdout before any
        caller touches it, so a malformed envelope (not JSON, or JSON that isn't an
        object — mixxxlib is still being built, so this is the likeliest failure any
        caller will see from it) is a named `ProviderError` (exit 9), never a raw
        `AttributeError`/`KeyError`/`TypeError` leaking a traceback at the owner."""
        try:
            env = json.loads(text)
        except ValueError as exc:
            raise ProviderError(f"mixxxlib printed no JSON envelope for {label}: {_truncate(text)}") from exc
        if not isinstance(env, dict):
            raise ProviderError(f"mixxxlib printed a malformed envelope for {label}: "
                                 f"expected a JSON object, got {type(env).__name__}: {_truncate(text)}")
        return env

    @staticmethod
    def _expect_list(value: Any, label: str) -> list:
        if not isinstance(value, list):
            raise ProviderError(f"mixxxlib {label} returned 'data' of type {type(value).__name__}, "
                                 f"expected a list (this is a mixxxlib bug; report it): {_truncate(value)}")
        return value

    @staticmethod
    def _expect_dict(value: Any, label: str) -> dict:
        if not isinstance(value, dict):
            raise ProviderError(f"mixxxlib {label} returned 'data' of type {type(value).__name__}, "
                                 f"expected an object (this is a mixxxlib bug; report it): {_truncate(value)}")
        return value

    def _info_meta_env(self) -> dict[str, Any]:
        if self._info is None:
            self._info = self._call("info")
        return self._info

    def _info_meta(self) -> dict[str, Any]:
        data = self._expect_dict(self._info_meta_env().get("data"), "info")
        schema = data.get("schema")
        # Fix round 1, Fix 2: `schema_unverified` used to look for a warning
        # code (`schema_unverified`) that nothing — no fixture, no stub path,
        # no part of the mixxxlib contract we were given — ever establishes
        # mixxxlib emits, so the key was always `False` and worse than absent
        # (§7.3 names `schema: {version, ceiling, verdict}` as the thing
        # `info` actually reports). Derive it from the verdict we already
        # capture wholesale in `meta["schema"]` instead: anything other than
        # an explicit "supported" is unverified.
        verdict = schema.get("verdict") if isinstance(schema, dict) else None
        return {"schema": schema, "mixxxlib_version": data.get("version"), "schema_unverified": verdict != "supported"}

    # ── mutations (Cycle 2 §6.3, plan decision D10) ──
    def _argv(self, cmd: tuple[str, ...], mutating: bool) -> list[str]:
        argv = [self.provider.mixxxlib_path]
        if self.provider.settings_path:
            argv += ["--settings-path", self.provider.settings_path]
        argv += [*cmd, "--json"]
        # Only mixxxlib's destructive commands take --yes; `crate create` rejects it
        # with a usage error (exit 2), so it must not be passed there.
        if mutating and tuple(cmd[:2]) in _NEEDS_YES:
            argv.append("--yes")
        return argv

    @staticmethod
    def _verdict(stderr: str) -> tuple[bool | None, str | None, str | None, dict[str, Any], str]:
        """Plan decision D10: read mixxxlib's error envelope and decide whether Mixxx was
        mutated. `run_mutation` (mixxxlib/db/connection.py) does guards → validate → backup →
        file actions → BEGIN IMMEDIATE/COMMIT → integrity_check, so:
          - details.integrity present          → the COMMIT happened → committed=True
          - no integrity, no backup            → failed before create_backup → committed=False
          - no integrity, backup+file_rollback → rolled back after backup → committed=False
          - backup with neither marker         → unknown state → committed=None (fail safe)
          - envelope not interpretable         → committed=None (fail safe)"""
        try:
            env = json.loads(stderr) if stderr else None
        except ValueError:
            env = None
        err = env.get("error") if isinstance(env, dict) else None
        if not isinstance(err, dict):
            return None, None, None, {}, (stderr or "").strip()[:200] or "no error envelope"
        details = err.get("details") if isinstance(err.get("details"), dict) else {}
        backup = details.get("backup") if isinstance(details.get("backup"), str) else None
        integrity = details.get("integrity") if isinstance(details.get("integrity"), str) else None
        message = str(err.get("message") or err.get("code") or "mixxxlib error")
        if integrity is not None:
            return True, backup, integrity, details, message
        if backup is None or "file_rollback" in details:
            return False, backup, None, details, message
        return None, backup, None, details, message

    def _mutate(self, *cmd: str) -> dict[str, Any]:
        self.request_count += 1
        label = " ".join(cmd)
        try:
            p = self._run(self._argv(cmd, mutating=True), capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise ProviderError(f"mixxxlib executable not found at {self.provider.mixxxlib_path!r} (set mixxxlibPath on the provider note)") from exc
        if p.returncode != 0:
            if p.returncode == 5:
                # Ruling R24 (final review M12): see `_call` above. `core/crates.write_crates`
                # still escalates this to exit 10 when crates are already committed.
                raise LockedError(f"close Mixxx and retry (mixxxlib exit 5: mixxx_running: {(p.stderr or '').strip()[:200]})",
                                  choices=("quit Mixxx and re-run the command",))
            committed, backup, integrity, details, message = self._verdict(p.stderr or "")
            name = EXIT_NAMES.get(p.returncode, "unknown")
            raise MutationFailed(f"mixxxlib {label} failed (exit {p.returncode}: {name}: {message})",
                                 committed=committed, backup=backup, integrity=integrity, details=details)
        env = self._parse_envelope(p.stdout, label)
        if env.get("ok") is not True or "data" not in env:
            raise MutationFailed(f"mixxxlib {label} exited 0 but its envelope is not ok/data (this is a mixxxlib bug; report it): {_truncate(env)}",
                                 committed=None)
        return env

    @staticmethod
    def _outcome(env: dict[str, Any]) -> MutationOutcome:
        m = env.get("mutation") if isinstance(env.get("mutation"), dict) else {}
        return MutationOutcome(backup=m.get("backup"), integrity=m.get("integrity"), data=dict(env.get("data") or {}))

    def create_container(self, noun: str, container_name: str) -> tuple[ContainerInfo, MutationOutcome]:
        self._check_noun(noun)
        if noun != "crate":
            raise ProviderError("mixxxlib creates crates only")
        env = self._mutate("crate", "create", container_name)
        outcome = self._outcome(env)
        # Final review I1: `_mutate` returned, so mixxxlib exited 0 with `ok: true` — the
        # crate IS in the database. A data-shape failure reading its result is therefore a
        # POST-COMMIT failure, not a plain provider error: raise it as `MutationFailed`
        # with `committed=True` so `core/crates.write_crates` classifies it exit 10 (Mixxx
        # was touched) instead of exit 9 ("unmutated"), per plan decision D10.
        try:
            crate = self._expect_dict(self._expect_dict(env.get("data"), "crate create").get("crate"), "crate create crate")
            return ContainerInfo(str(crate["id"]), crate["name"], crate.get("track_count")), outcome
        except (ProviderError, KeyError) as exc:
            raise MutationFailed(f"mixxxlib crate create {container_name!r} committed but its result could not be read: {exc}",
                                 committed=True, backup=outcome.backup, integrity=outcome.integrity) from exc

    def set_members(self, noun: str, container_id: str, track_ids: list[str]) -> MutationOutcome:
        self._check_noun(noun)
        if noun != "crate":
            raise ProviderError("mixxxlib sets crate membership only")
        env = self._mutate("crate", "set-tracks", container_id, "--id", *track_ids)
        return self._outcome(env)

    def source_mtime(self) -> datetime | None:
        data = self._expect_dict(self._info_meta_env().get("data"), "info")
        paths = data.get("paths") if isinstance(data.get("paths"), dict) else {}
        db = paths.get("db")
        if not isinstance(db, str) or not db:
            return None
        try:
            return datetime.fromtimestamp(os.path.getmtime(db), tz=timezone.utc)
        except OSError:
            return None

    # ── containers ──
    def _list_containers(self, noun: str) -> list[ContainerInfo]:
        if noun == "library":
            return [ContainerInfo(WHOLE_LIBRARY, WHOLE_LIBRARY_NAME, None)]
        if noun == "playlist":
            raise ProviderError("mixxxlib has no playlist commands yet (its follow-on after nested crates); use a crate or the whole library")
        env = self._call("crate", "list")
        data = self._expect_list(env.get("data"), "crate list")
        out = []
        for c in data:
            c = self._expect_dict(c, "crate list entry")
            if "id" not in c or "name" not in c:
                raise ProviderError(f"mixxxlib crate list entry is missing id/name "
                                     f"(this is a mixxxlib bug; report it): {_truncate(c)}")
            out.append(ContainerInfo(str(c["id"]), c["name"], c.get("track_count"), str(c["parent_id"]) if c.get("parent_id") is not None else None))
        return out

    def _fetch_container(self, noun: str, container_id: str) -> Snapshot:
        meta: dict[str, Any] = dict(self._info_meta())
        if noun == "library":
            env = self._call("track", "list")
            name, tracks = WHOLE_LIBRARY_NAME, self._expect_list(env.get("data"), "track list")
        elif noun == "crate":
            env = self._call("crate", "show", container_id, "--id", "--tracks")
            data = self._expect_dict(env.get("data"), "crate show")
            crate = self._expect_dict(data.get("crate"), "crate show crate")
            if "name" not in crate:
                raise ProviderError(f"mixxxlib crate show data is missing crate.name "
                                     f"(this is a mixxxlib bug; report it): {_truncate(crate)}")
            name, tracks = crate["name"], self._expect_list(data.get("tracks"), "crate show tracks")
        else:
            raise ProviderError("mixxxlib has no playlist commands yet")
        warnings = list(env.get("warnings") or [])
        records: list[CanonicalRecord] = []
        missing: list[str] = []
        check_failed = False
        try:
            ordered = sorted(tracks, key=lambda t: t["id"])
        except (KeyError, TypeError) as exc:
            raise ProviderError(f"mixxxlib {noun} track entry is malformed "
                                 f"(this is a mixxxlib bug; report it): {exc}") from exc
        for i, t in enumerate(ordered, start=1):
            try:
                path = t["location"]["path"]
                md, audio, book = t.get("metadata") or {}, t.get("audio") or {}, t.get("bookkeeping") or {}
                key = md.get("key") or {}
                try:
                    exists = self._exists(path)
                except OSError:
                    exists = False
                    check_failed = True
                if not exists:
                    missing.append(path)
                track_id = str(t["id"])
                # Task 29 (final-review.md HIGH 2): `year`, `bpm` and `duration` are
                # raw, untrusted tag/analysis values — mixxxlib's own JSON declares
                # `year` a string (the raw ID3 tag) and the committed fixtures show
                # clean 4-digit strings and null, but a tag editor or a corrupt file
                # can leave anything in any of the three. Each is a DATE/NUMBER
                # attribute (`core.values.SCHEMA`), so an unparseable value must
                # degrade to `None` plus a warning naming the track — never reach
                # `core.values._date`/`_num` raw, where it aborts `apply` mid-sync
                # (repro5) instead of being reported as broken content.
                has_album = bool(md.get("album"))
                year_raw = md.get("year")
                year = _raw_year(year_raw) if has_album else None
                if has_album and year_raw is not None and year is None:
                    warnings.append(_tag_warning(track_id, path, "year", year_raw))
                bpm_raw = md.get("bpm")
                bpm = _raw_number(bpm_raw)
                if bpm_raw is not None and bpm is None:
                    warnings.append(_tag_warning(track_id, path, "bpm", bpm_raw))
                duration_raw = audio.get("duration")
                duration = _raw_number(duration_raw)
                if duration_raw is not None and duration is None:
                    warnings.append(_tag_warning(track_id, path, "duration", duration_raw))
                records.append(CanonicalRecord(
                    provider=self.provider.name, provider_item_id=track_id, isrc=None, title=md.get("title") or "",
                    artists=[{"name": md.get("artist") or "", "provider_artist_id": None}],
                    album={"name": md["album"], "provider_album_id": None, "release_date": year} if has_album else None,
                    duration_ms=int(round((duration or 0) * 1000)) or None, added_at=_iso_z(book.get("datetime_added")),
                    position=i, local_path=path, filetype=audio.get("filetype"), bpm=bpm, key=_camelot_key(key),
                ))
            except (KeyError, TypeError, AttributeError) as exc:
                raise ProviderError(f"mixxxlib {noun} track entry is malformed "
                                     f"(this is a mixxxlib bug; report it): {exc}") from exc
        # Fix round 1, Fix 3: a live filesystem check cannot tell "the owner
        # deleted everything" apart from "the library root is an unmounted
        # drive" — both look identical (every path missing). The cached
        # per-track `fs_deleted` flag would not have this failure mode, but we
        # still prefer the live check for freshness (Tasks 15/18/19 already
        # consume `paths_verified`/`paths_missing`/`missing_paths`, not a
        # per-record boolean); so make the ambiguous case visible instead of
        # silent, and let the caller (Task 15/20) decide whether to refuse.
        if tracks and len(missing) == len(tracks):
            warnings.append({"code": "library_root_unavailable",
                              "message": f"every one of {len(tracks)} track path(s) in {noun} {container_id!r} was missing; "
                                         f"the library root may be unmounted rather than the library being empty",
                              "details": {}})
        meta["warnings"] = warnings
        meta["mixxx_running"] = any(w.get("code") == "mixxx_running" for w in warnings)
        meta.update({"row_count": len(tracks), "paths_verified": len(tracks) - len(missing), "paths_missing": len(missing),
                     "missing_paths": missing,
                     # Fix round 1, Fix 3: this is now a measurement, not a
                     # constant claim — it is False only when a live
                     # `os.path.exists` check itself failed (e.g. an OSError
                     # from an unreadable parent directory), in which case the
                     # verified/missing counts above rest on an assumed-missing
                     # fallback rather than a completed check.
                     "fs_deleted_trusted": not check_failed, "requests": self.request_count})
        return Snapshot(self.provider.name, noun, container_id, name, records, meta)

    def fetch_signals(self, skip: frozenset[str] = frozenset()) -> dict[str, list[CanonicalRecord]]:
        return {}


def create(provider: ProviderConfig, role: str) -> MixxxAdapter:
    return MixxxAdapter(provider, role)
