"""The write plan (§4.2): an ordered list of zone-tagged operations over refs.

`build_plan()` (Task 19) turns a diff plus the backend's current records into
this list; a backend renders it. Every applied operation reports in the same
shape as `describe`, so the sync report is derived from the applied plan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union

from songspindle.core.records import Memberships, Ref


@dataclass(frozen=True)
class SystemChild:
    title: str
    content: str
    mime: str = "text/html"


@dataclass(frozen=True)
class Create:
    ref: Ref
    title: str
    body: str
    attributes: dict[str, Any]             # system AND owner attributes: creation is the only owner write
    memberships: Memberships
    children: tuple[SystemChild, ...] = ()
    mime: str = "text/html"                # for symmetry with SystemChild/SetSystemNote, which both already carry it


@dataclass(frozen=True)
class SetSystemAttributes:
    ref: Ref
    attributes: dict[str, Any]             # the complete desired system set; absent means "remove"
    hand_edits: tuple[tuple[str, Any, Any], ...] = ()


@dataclass(frozen=True)
class SetMemberships:
    ref: Ref
    memberships: Memberships


@dataclass(frozen=True)
class SetSystemNote:
    ref: Ref                               # the owner note (a song, or LIBRARY_REF for dashboard widgets)
    title: str
    content: str
    mime: str = "text/html"


@dataclass(frozen=True)
class SetStatus:
    """Zone `transition`: the only owner-attribute write after creation (§9.4)."""
    ref: Ref
    status: str
    actor: str
    extra: dict[str, Any] = field(default_factory=dict)   # statusNote, recheckAfter
    reason: str = ""


@dataclass(frozen=True)
class AppendLink:
    ref: Ref
    link: dict[str, Any]


@dataclass(frozen=True)
class RejectLink:
    ref: Ref
    url: str
    reason: str


@dataclass(frozen=True)
class RestoreLink:
    """Zone `links`: return a rejected link to `candidate` (§9.6, R29).

    Carries `actor` and `today` unlike `RejectLink`, for `AmendLink`'s reason: a restore
    appends an `amendments` record, and that record's date must be the one a dry run
    printed rather than whatever the clock says when the write lands.
    """
    ref: Ref
    url: str
    reason: str
    actor: str
    today: str


@dataclass(frozen=True)
class AmendLink:
    """Zone `links`: correct a recorded link's non-identity facts in place (§9.6).

    The ONLY operation that modifies an existing link entry, and it exists because
    append-only had made a mis-recorded price unfixable: `link add` on a URL already
    present writes nothing, and the Links note may not be hand-edited, so the only way to
    correct a price was to reject a page that was right. `core.links.amend_link` decides
    what may change; `url`, `link_kind`, `status`, `rejected_reason` and `found_at` never
    can, so no status moves without the state machine, and the old value survives in the
    entry's own `amendments` list. `today` is carried on the op rather than read from a
    clock, so a dry run describes exactly what the real run will write.
    """
    ref: Ref
    url: str
    changes: dict[str, Any]
    actor: str
    reason: str
    today: str


@dataclass(frozen=True)
class SetView:
    name: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Delete:
    """Zone `deletion` (Cycle 2 §2.1, §7.1): remove a tool-created note and its
    `#songspindleSystem` children. Never cascades to member songs; never removes a note
    with an owner-placed child. `reason` is the prune reason code, for the audit."""
    ref: Ref
    reason: str = ""


@dataclass(frozen=True)
class ReIdentify:
    """Zone `identity` (R30): rewrite a note's `identity` label in place.

    The ONLY operation permitted to change an identity, and the only reason it exists:
    `identity` was a label only `_create()` ever wrote, so when the notation for a type
    changed, the next sync computed an identity no note carried, found nothing, and
    created a second note beside each existing one.

    Creates and deletes nothing, and touches exactly one label, so the inverse of any
    run is another run. Refuses when another note already holds `new_identity` — the
    superseded note must be pruned first, which is why prune precedes re-notation.
    """
    ref: Ref
    new_identity: str


Op = Union[Create, SetSystemAttributes, SetMemberships, SetSystemNote, SetStatus, AppendLink, RejectLink, AmendLink,
           RestoreLink, SetView, Delete, ReIdentify]

ZONES = {Create: "creation", SetSystemAttributes: "system", SetMemberships: "system", SetSystemNote: "system note",
         SetStatus: "transition", AppendLink: "links", RejectLink: "links", AmendLink: "links", RestoreLink: "links", SetView: "views", Delete: "deletion",
         ReIdentify: "identity"}

ACTIONS = ("created", "updated", "unchanged", "refused", "existing", "deleted")


@dataclass(frozen=True)
class OpResult:
    op: Op
    action: str
    note_id: str | None = None
    detail: str = ""        # free-form, backend-specific context for describe_line() and
                             # human-facing reports; no cross-backend format is guaranteed
                             # for its contents (e.g. no stable change-name vocabulary), so
                             # nothing should parse it to prove a behavioural invariant


PlanReport = list[OpResult]


def zone(op: Op) -> str:
    return ZONES[type(op)]


_VERB = {"created": "CREATE", "updated": "UPDATE", "unchanged": "KEEP", "refused": "REFUSE", "existing": "EXISTS", "deleted": "DELETE"}


def _subject(op: Op) -> str:
    if isinstance(op, SetView):
        return f"view {op.name}"
    return f"{op.ref.type} {op.ref.identity}"


def _what(r: OpResult) -> str:
    op = r.op
    if isinstance(op, Create):
        return repr(op.title)
    if isinstance(op, SetSystemAttributes):
        s = r.detail or "attributes"
        if op.hand_edits:
            # Plain str(), not !r-then-strip: repr-then-strip deletes apostrophes
            # *inside* values (a song titled "Don't Stop" must not become "Dont Stop").
            s += "  [hand edit: " + "; ".join(f"{k} {old} → {new}" for k, old, new in op.hand_edits) + "]"
        return s
    if isinstance(op, SetMemberships):
        return "memberships" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, SetSystemNote):
        return f"{op.title!r}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, SetStatus):
        return f"status → {op.status} ({op.actor}: {op.reason})" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, AppendLink):
        return f"link {op.link.get('url')}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, RejectLink):
        return f"reject {op.url}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, AmendLink):
        return f"amend {op.url} ({op.actor}: {op.reason})" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, RestoreLink):
        return f"restore {op.url} ({op.actor}: {op.reason})" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, Delete):
        return (op.reason or "delete") + (f"  {r.detail}" if r.detail else "")
    return r.detail


def describe_line(r: OpResult) -> str:
    return f"{_VERB[r.action]:<8} {_subject(r.op)}  {_what(r)}".rstrip()


def summary(report: PlanReport) -> dict[str, int]:
    out = {a: 0 for a in ACTIONS}
    for r in report:
        out[r.action] += 1
    return out


# ── the builder (§9.4) ──
import json as _json
from typing import TYPE_CHECKING

from songspindle.core import values as V
from songspindle.core.match import identity_of
from songspindle.core.records import LIBRARY_REF, album_identity, artist_identity
from songspindle.core.render import album_title, song_body_html, song_title, sync_details_html
from songspindle.core.state_machine import sync_advance_to_playable
from songspindle.core.normalize import normalize_artists, normalize_title

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.config.records import LibraryConfig
    from songspindle.state.index import Index

INVALID_TAG = "songspindle/invalid"

# `values.CONTENT_TYPES` lists ("album", "artist", ...) — album BEFORE artist — and
# every other consumer only uses it as a type-membership filter or an unordered
# enumeration, never as a creation sequence (its comment now says so). Creation
# order is a real dependency here, though: an album's own relation table
# (`values.RELATIONS["album"] == {"albumArtist": True}`) means an album's `Create`
# carries a membership onto its artist(s), so the artist note must already exist
# (or be `known` from earlier in this same plan) when the album is created, or
# `_unresolvable_membership_target` refuses the whole create and writes nothing
# (§4.2, trap 5: "an unresolvable membership target refuses the whole op").
# Verified empirically: sorting Create ops by `CONTENT_TYPES`'s literal order
# refuses every album create on a first sync, because no artist has been created
# yet. §4.2's own prose only promises albums/artists/containers as a GROUP precede
# songs — it never orders the three against each other — so this local order is
# the one that actually satisfies every real dependency.
_CREATE_ORDER = ("artist", "album", "source_container", "library_container", "song")


def _identity_rung(identity: str) -> int:
    """Precedence for picking the winning identity within a norm_key group
    (Finding 1): lower wins. Checked every identity form a song diff entry can
    carry before writing this — `core.match.identity_of` produces only `isrc:`
    and `key:<norm_key>`; `core.diff.py`'s `lib_entry` (library-only rows no
    source track claimed) used to produce a third, bare `<provider>:<item id>`
    form that never went through `identity_of` at all and carried no matching
    provenance of its own. Cycle 2 §7.5 retired that third form: `lib_entry`
    now derives a library-only row's identity from `identity_of(None, norm_key)`
    like any other ISRC-less track, so no code path still produces the bare
    form. It survives only on notes written before Cycle 2, which `songspindle
    prune` retires as `superseded-identity`; this function still ranks it
    below `key:` so any such legacy note loses to a current identity rather
    than winning by accident. There is no literal "binding:"-prefixed identity
    anywhere in the codebase — `via` (binding/isrc/fresh, MATCHING.md's ladder)
    records *how* a source track matched a library row, but never changes the
    identity STRING, which is always the source track's own `isrc:`/`key:`
    (or, on a pre-Cycle-2 note, the legacy bare provider:id form). So the
    highest-information, most stable form (`isrc:`) outranks the
    normalised-key form (`key:`), which outranks the legacy bare library-row id
    (least stable: an arbitrary library item id, not even norm_key-derived).
    """
    if identity.startswith("isrc:"):
        return 0
    if identity.startswith("key:"):
        return 1
    return 2


@dataclass
class Desired:
    ref: Ref
    title: str
    body: str
    attributes: dict[str, Any]          # system + (for creates) owner defaults
    memberships: Memberships
    children: tuple[SystemChild, ...] = ()
    details: str | None = None          # Sync details HTML (songs)
    tags: list[str] = field(default_factory=list)


@dataclass
class PlanStats:
    hand_edits: list[tuple[Ref, str, Any, Any]] = field(default_factory=list)
    tag_changes: list[tuple[Ref, list[str], list[str]]] = field(default_factory=list)
    status_advances: list[Ref] = field(default_factory=list)
    title_drift: list[tuple[Ref, str, str]] = field(default_factory=list)
    score_deltas: list[tuple[Ref, Any, Any]] = field(default_factory=list)


@dataclass
class PlanInputs:
    diffs: list[dict[str, Any]]
    current: dict[str, list["Record"]]
    index: "Index"
    config: "LibraryConfig"
    today: str
    now: str
    validate_flagged: set[str] = field(default_factory=set)
    links: dict[str, list[dict[str, Any]]] = field(default_factory=dict)     # song identity → links (existing songs)


def _id_label(adapter: str, suffix: str) -> str:
    return f"{adapter}{suffix}"


def _adapter_of(config: "LibraryConfig", provider_name: str) -> str:
    p = config.providers.get(provider_name)
    return p.adapter if p else provider_name


def _details_hash(text: str) -> str:
    import hashlib
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def managed_diffs(diffs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The diffs with every song SongSpindle does not manage left out.

    A song is managed only when a pair names it explicitly: a source container wants
    it, or it sits in a paired library container narrower than the whole library (a
    crate). A whole-library pair (`libraryNoun=library`) is there to MATCH, so that a
    wanted track already somewhere in Mixxx counts as playable rather than a gap; its
    `library_only` rows are every Mixxx track outside the pair's source, and turning
    each into a song (plus album and artist) note made SongSpindle manage the owner's
    entire Mixxx library. Such a row is kept only when another entry this run already
    manages claims one of its library rows, so the note it merges onto still records
    that it is playable in the whole library."""
    def whole_library(d: dict[str, Any]) -> bool:
        return d["_meta"]["containers"][d["_meta"]["library"]].get("noun") == "library"

    def unclaimed(d: dict[str, Any], e: dict[str, Any]) -> bool:
        return whole_library(d) and e["direction"] == "library_only" and not e["wanted_in"]

    claimed = {i for d in diffs for e in d["songs"] if not unclaimed(d, e) for i in e["library_item_ids"]}
    return [{**d, "songs": [e for e in d["songs"] if not unclaimed(d, e) or claimed & set(e["library_item_ids"])]} for d in diffs]


def build_plan(inp: PlanInputs) -> tuple[list[Op], dict[Ref, Desired], PlanStats]:
    cfg, stats = inp.config, PlanStats()
    current: dict[Ref, "Record"] = {r.ref: r for t in inp.current for r in inp.current[t]}
    # Partial-run scope (§9.4). `pair` and the container memberships are set-valued
    # facts that span every pair, but a run only ever computes them for the pairs it
    # was asked to sync. Rewriting them wholesale from this run's accumulators is
    # therefore correct only when the run covers every enabled pair. `sync --pair X`
    # on a multi-pair library would otherwise narrow every note to X alone and drop
    # the other pairs' membership — on the owner's two-pair library that is ~1200
    # notes, a silent halving of `pair` and `playableIn` that the next full sync has
    # to rebuild, and nothing in the report says a scope was lost rather than gained.
    #
    # The repair is a merge, NOT a blanket union with whatever the note already says:
    # a full sync must still be able to REMOVE a membership the owner really did drop
    # (a track pulled from a crate), and unioning unconditionally would make every
    # removal impossible — a worse bug than the one being fixed. So this run stays
    # authoritative for everything inside its own scope, and only facts belonging to
    # pairs it never looked at are carried over from the stored note.
    synced_pairs = {d["_meta"]["pair"] for d in inp.diffs}
    run_containers = {cid for d in inp.diffs for cid in d["_meta"]["containers"]}
    song_diffs = managed_diffs(inp.diffs)     # containers below still see every row; songs, albums, artists don't

    def _merge_pairs(cur: Any, computed: set[str]) -> list[str]:
        """This run's pair ids, plus any stored id naming a pair it did not sync."""
        stored = set(cur.attributes.get("pair") or []) if cur is not None else set()
        return sorted(computed | (stored - synced_pairs))

    # A stored ref out of this run's scope is retained only for a pair the run merely
    # didn't sync. A `wantedIn` ref to a source container NO enabled pair or tag
    # mapping wants any more (the owner re-pointed or disabled the pair) has nothing
    # left to justify it; retaining it left every such song stale for ever.
    from songspindle.config.records import live_wanted      # config -> backends -> plan: import here, not at module top
    live_wanted_ids, _ = live_wanted(cfg, inp.current.get("source_container", []))

    def _merge_containers(cur_refs: tuple[Ref, ...], computed: tuple[Ref, ...], live: set[str] | None = None) -> tuple[Ref, ...]:
        """This run's container refs, plus stored refs no in-scope container accounts
        for. A container this run DID load stays this run's to add or remove.

        Stored order is preserved and new refs appended, rather than putting the
        computed ones first: `Memberships` compares as tuples, so a pure reordering
        is an update like any other and would rewrite every note that merely gained a
        retained ref. With this ordering an unchanged full run returns `cur_refs`
        exactly, which is what keeps §9.4 ("a second sync over unchanged inputs
        applies zero operations") true for the membership half."""
        keep = set(computed) | {r for r in cur_refs if r.identity not in run_containers and (live is None or r.identity in live)}
        ordered = [r for r in cur_refs if r in keep] + [r for r in computed if r not in cur_refs]
        return tuple(dict.fromkeys(ordered))
    albums_by_norm_name = {normalize_title(r.attributes.get("albumName") or "", ()): r.identity
                           for r in inp.current.get("album", []) if not r.identity.startswith("name:")}
    # Brief defect: without this pass, name-based album adoption (§6.1) only ever sees
    # an id-based album that a PREVIOUS sync already created — never one discovered in
    # THIS SAME run's own diffs. A song whose album carries a provider id and a song
    # whose (same, real) album does not are routinely in the very same diff (exactly
    # `tests/test_build_plan.py`'s fixture: CloZee's "Evasion" from Spotify, with an id,
    # and from the Mixxx library, without one) — on a first sync into an empty library,
    # that produced two separate album notes for one real album, merged into one only a
    # round later. That merge is itself a `SetSystemAttributes` the next sync emits over
    # otherwise-unchanged inputs, directly breaking "a second sync over unchanged inputs
    # applies zero operations" (§9.4). Seed the map with every id-based album this run's
    # diffs name, before accumulating any song, so the single pass below adopts
    # correctly the first time. `setdefault` keeps an existing note's identity (from
    # `current`) over one freshly seen this run, so a note already created never loses
    # the identity it was created under.
    for d in song_diffs:
        for e in d["songs"]:
            alb = e.get("album")
            if alb and alb.get("name") and alb.get("provider_album_id"):
                albums_by_norm_name.setdefault(normalize_title(alb["name"], ()), album_identity(e["provider"], alb["provider_album_id"], alb["name"]))
    desired: dict[Ref, Desired] = {}

    # ── containers ──
    for d in inp.diffs:
        pair_id = d["_meta"]["pair"]
        lib_identity = d["_meta"]["library"]
        for cid, c in d["_meta"]["containers"].items():
            t = "source_container" if c["role"] == "source" else "library_container"
            ref = Ref(t, cid)
            in_it = [e for e in d["songs"] if cid in (e["wanted_in"] if c["role"] == "source" else e["playable_in"])]
            attrs: dict[str, Any] = {"identity": cid, "provider": c["provider"], "providerRole": c["role"], "containerNoun": c["noun"],
                                     "containerId": c["container_id"], "containerName": c["name"], "pair": [pair_id],
                                     "trackCount": c["record_count"], "lastFetched": c["fetched_at"], "snapshotHash": c["snapshot_hash"]}
            m = c.get("meta") or {}
            if c["role"] == "source":
                adds = [e["added_at"] for e in in_it if e.get("added_at")]
                attrs.update({"distinctIsrcs": sum(1 for e in in_it if e["isrc"]), "duplicateReleases": max(0, c["record_count"] - len(in_it)),
                              "episodesSkipped": m.get("episodes_skipped"), "localFiles": m.get("local_files_skipped"),
                              "oldestAdded": min(adds) if adds else None, "newestAdded": max(adds) if adds else None})
                paired = (Ref("library_container", lib_identity),)
            else:
                fmts: dict[str, int] = {}
                for e in in_it:
                    for r in e["library_records"]:
                        fmts[r.get("filetype") or "?"] = fmts.get(r.get("filetype") or "?", 0) + 1
                if c.get("discovered"):
                    attrs["pair"] = []
                    attrs.update({"trackRows": m.get("row_count", c["record_count"]), "formats": [f"{k}={v}" for k, v in sorted(fmts.items())],
                                  "missingBpm": sum(1 for e in in_it for r in e["library_records"] if not r.get("bpm")),
                                  "pathsVerified": m.get("paths_verified"), "pathsMissing": m.get("paths_missing"),
                                  "sourceOnlyCount": None, "libraryOnlyCount": None, "overlapCount": None})
                    paired = ()
                else:
                    s = d["summary"]
                    attrs.update({"trackRows": m.get("row_count", c["record_count"]), "formats": [f"{k}={v}" for k, v in sorted(fmts.items())],
                                  "missingBpm": sum(1 for e in in_it for r in e["library_records"] if not r.get("bpm")),
                                  "pathsVerified": m.get("paths_verified"), "pathsMissing": m.get("paths_missing"),
                                  "sourceOnlyCount": s["source_only"], "libraryOnlyCount": s["library_only"], "overlapCount": s["both"]})
                    paired = tuple(Ref("source_container", x) for x, cc in d["_meta"]["containers"].items() if cc["role"] == "source" and cc["is_pair_source"])
            cur_rec = current.get(ref)
            gen_by = None
            if t == "library_container" and cur_rec is not None:
                # Plan decision D3: apply-owned metadata (Cycle 2 §3.2) survives sync untouched.
                for k in V.GENERATION_ATTRIBUTES:
                    if k in cur_rec.attributes:
                        attrs[k] = cur_rec.attributes[k]
                gen_by = cur_rec.memberships.generated_by
            prev = desired.get(ref)
            # A discovered container never takes part in the cross-pair `pair` merge below:
            # its contract (brief, Cycle 2 §6.1) is `pair=[]` always, regardless of how many
            # pairs sharing this library provider happen to see it in their own diff's
            # manifest. Without this guard, a second pair processing the SAME discovered
            # crate would find `prev` (this container, already desired with `pair=[]` from
            # the first pair) and merge `pair_id` into it, leaking a pair scope onto a
            # container `core/queue.py` must treat as unscoped (reviewer finding, Fix round 2).
            if prev and not c.get("discovered"):
                attrs["pair"] = sorted(set(prev.attributes["pair"]) | {pair_id})
                paired = tuple(dict.fromkeys(prev.memberships.paired + paired))
            if not c.get("discovered"):
                # `prev` only unions across the diffs of THIS run; the stored note is
                # what carries a pair this run was not asked about. Guarded by the same
                # `discovered` contract as above — a discovered container is `pair=[]`
                # always, so there is nothing to retain and retaining would leak scope.
                attrs["pair"] = _merge_pairs(cur_rec, set(attrs["pair"]))
                if cur_rec is not None:
                    paired = _merge_containers(cur_rec.memberships.paired, paired)
            desired[ref] = Desired(ref, c["name"], f"<h1>{c['name']}</h1><p>{c['provider']} {c['noun']} {c['container_id']}. This note's body is yours.</p>",
                                   attrs, Memberships(paired=paired, generated_by=gen_by))

    # ── albums and artists (aggregated over every pair's songs) ──
    album_acc: dict[Ref, dict[str, Any]] = {}
    artist_acc: dict[Ref, dict[str, Any]] = {}
    for d in song_diffs:
        for e in d["songs"]:
            provider = e["provider"]
            queued = e["direction"] == "source_only" and not e["excluded"]
            playable = bool(e["playable_in"])
            alb = e.get("album")
            if alb and alb.get("name"):
                ident = album_identity(provider, alb.get("provider_album_id"), alb["name"])
                if ident.startswith("name:") and normalize_title(alb["name"], ()) in albums_by_norm_name:
                    ident = albums_by_norm_name[normalize_title(alb["name"], ())]          # adoption (§6.1)
                a = album_acc.setdefault(Ref("album", ident), {"name": alb["name"], "provider": provider, "album_id": alb.get("provider_album_id"),
                                                               "release_date": alb.get("release_date"), "album_type": alb.get("album_type"),
                                                               "total_tracks": alb.get("total_tracks"), "cover_url": alb.get("cover_url"),
                                                               "artists": [], "known": 0, "queued": 0, "playable": 0})
                a["known"] += 1; a["queued"] += int(queued); a["playable"] += int(playable)
                for aa in (alb.get("artists") or e["artists"][:1]):
                    if not aa.get("name"):
                        continue
                    # Brief defect: the scaffold appended `aa` verbatim and later called
                    # `artist_identity` on it directly — but an album's artist name can be
                    # an unsplit "feat." composite (a library-only track's raw tag, never
                    # run through a provider's per-artist split), and `artist_identity`
                    # deliberately raises on exactly that shape (one artist, one note;
                    # see `core/records.py`). Split here too, the same way the per-song
                    # artist loop below already does, so an album's artist list is never a
                    # name `artist_identity` refuses.
                    for part in [aa["name"]] if aa.get("provider_artist_id") else _split_artists(aa["name"]):
                        part = part.strip()
                        if part and part not in [x["name"] for x in a["artists"]]:
                            a["artists"].append({"name": part, "provider_artist_id": aa.get("provider_artist_id")})
            top = bool(((e.get("score") or {}).get("signals") or {}).get("top_tracks", {}).get("fired"))
            for art in e["artists"]:
                if not art.get("name"):
                    continue
                for part in [art["name"]] if art.get("provider_artist_id") else _split_artists(art["name"]):
                    ident = artist_identity(provider, art.get("provider_artist_id"), part)
                    r = artist_acc.setdefault(Ref("artist", ident), {"name": part.strip(), "provider": provider, "artist_id": art.get("provider_artist_id"),
                                                                     "queued": 0, "known": 0, "top": False, "library_count": 0, "affinity_points": 0.0})
                    r["known"] += 1; r["queued"] += int(queued); r["top"] = r["top"] or top
        for norm, info in (d.get("artists") or {}).items():
            ident = artist_identity(d["_meta"]["score_basis"]["provider"], None, info["name"])
            # The library-wide affinity table names every artist in the whole Mixxx
            # library; it annotates the artists of managed songs and never creates
            # one of its own (see `managed_diffs`).
            r = artist_acc.get(Ref("artist", ident))
            if r is None:
                continue
            r["library_count"], r["affinity_points"] = info["library_count"], info["affinity_points"]
    for ref, a in album_acc.items():
        adapter = _adapter_of(cfg, a["provider"])
        attrs = {"identity": ref.identity, "albumName": a["name"], "albumType": a["album_type"], "releaseDate": a["release_date"],
                 "totalTracks": a["total_tracks"], "knownTracks": a["known"], "coverUrl": a["cover_url"], "queuedTracks": a["queued"],
                 "playableTracks": a["playable"]}
        if a["album_id"]:
            attrs[_id_label(adapter, "AlbumId")] = a["album_id"]
        artist_refs = tuple(Ref("artist", artist_identity(a["provider"], aa.get("provider_artist_id"), aa["name"])) for aa in a["artists"])
        for aa, r in zip(a["artists"], artist_refs):
            artist_acc.setdefault(r, {"name": aa["name"], "provider": a["provider"], "artist_id": aa.get("provider_artist_id"), "queued": 0, "known": 0,
                                      "top": False, "library_count": 0, "affinity_points": 0.0})
        names = [aa["name"] for aa in a["artists"]]
        desired[ref] = Desired(ref, album_title(a["name"], names), f"<h1>{album_title(a['name'], names)}</h1><p>Lists only songs seen in a synced container, never a full tracklist.</p>",
                               attrs, Memberships(artists=artist_refs))
    for ref, r in artist_acc.items():
        attrs = {"identity": ref.identity, "artistName": r["name"], "libraryCount": r["library_count"], "affinityPoints": r["affinity_points"],
                 "isTopArtist": r["top"], "queuedCount": r["queued"]}
        if r["artist_id"] and r["provider"]:
            attrs[_id_label(_adapter_of(cfg, r["provider"]), "ArtistId")] = r["artist_id"]
        desired[ref] = Desired(ref, r["name"], f"<h1>{r['name']}</h1><p>This note's body is yours.</p>", attrs, Memberships())

    # ── songs (merged across pairs by identity) ──
    # Finding 1 (task-19-review.md): without a pre-pass, two diffs in the SAME
    # build_plan() call that report the SAME recording under different identities —
    # one provider supplies an ISRC (`isrc:X`), another reports `key:<norm_key>` (or,
    # for a library row no source track claimed, `diff.py::lib_entry`'s bare
    # `<provider>:<item id>` — checked: `core.match.identity_of` only ever produces
    # `isrc:`/`key:`, but that third form also reaches `song_acc` and must not be
    # assumed away) — used to key `song_acc` separately and create TWO permanent
    # notes on a first sync, because the identity-promotion branch below only ever
    # consults `current` (empty on a first sync), never the OTHER diffs in this same
    # call.
    #
    # Task 29 (final-review.md CRITICAL 1): the first attempt at this pre-pass keyed
    # it on `e["norm_key"]` ALONE, over every entry of every diff. `norm_key` equality
    # is the matching ladder's source<->LIBRARY normalised rung (MATCHING.md) — it is
    # NOT the source<->source identity rule. `core.match.collapse_source` keys on
    # `identity_of(isrc, nkey)` precisely so two source records sharing a norm_key but
    # carrying DIFFERENT ISRCs stay two recordings (trap 4), and `compute_diff` keeps
    # a `source_only`/`both` entry and a `library_only` entry sharing a norm_key
    # deliberately apart (an explicit owner `notMatch` binding is exactly this case).
    # The bare norm_key pre-pass re-merged both of those already-adjudicated splits.
    #
    # Each guard below only RESTATES a decision `compute_diff`/`collapse_source`
    # already made — no new comparison, no fuzzy matching (Ruling 132 still binds):
    #   1. only entries from DIFFERENT diffs may merge — two entries inside ONE diff
    #      were already adjudicated apart (or together) by `collapse_source`, so this
    #      pre-pass must never re-merge two entries of the same diff;
    #   2. a `library_only` entry merges with a non-`library_only` entry only when
    #      their `library_item_ids` INTERSECT. Task 33 / final-fix-review.md HIGH A:
    #      the first version of this guard tested `direction` instead — but guard 1
    #      above already excludes same-diff pairs, so guard 2 only ever runs ACROSS
    #      diffs, and across diffs a bare `direction` mismatch proves nothing:
    #      `compute_diff` only knows ITS OWN pair's source, so pair B calling a Mixxx
    #      row `library_only` is not an adjudication against pair A's `both` claim on
    #      that same row — it is the same recording, seen from a pair that doesn't
    #      source it (two ordinary pairs sharing one Mixxx crate reproduces this).
    #      Testing `library_item_ids` intersection instead restates the one fact that
    #      actually settles it — which library rows each entry claims, a fact
    #      `compute_diff` already computed — while still refusing to merge a
    #      `library_only` entry onto an unrelated `source_only`/`both` entry that
    #      shares a norm_key but claims different (or no) library rows, e.g. an owner
    #      `notMatch` binding's rejected pair;
    #   3. two entries that both carry a non-null ISRC never merge when those ISRCs
    #      differ — restates trap 4 directly.
    # Seed a norm_key → (diff index, winning entry) map from every diff's own songs,
    # exactly like the `albums_by_norm_name` pass above, then apply the three guards
    # per entry at the point of use, so an entry that fails any guard keeps its own
    # identity instead of collapsing onto the norm_key's winner. The complementary
    # `current`-based promotion a few lines below still handles the separate case of
    # a note already written under a superseded identity from a PREVIOUS sync.
    song_identity_by_norm_key: dict[str, tuple[int, dict[str, Any]]] = {}
    for diff_idx, d in enumerate(song_diffs):
        for e in d["songs"]:
            nk = e["norm_key"]
            best = song_identity_by_norm_key.get(nk)
            if best is None or (_identity_rung(e["identity"]), e["identity"]) < (_identity_rung(best[1]["identity"]), best[1]["identity"]):
                song_identity_by_norm_key[nk] = (diff_idx, e)

    def _merge_target(diff_idx: int, e: dict[str, Any]) -> str:
        best = song_identity_by_norm_key.get(e["norm_key"])
        if best is None:
            return e["identity"]
        best_diff_idx, best_entry = best
        if best_diff_idx == diff_idx:                                                           # guard 1
            return e["identity"]
        lo, other = (e, best_entry) if e["direction"] == "library_only" else \
                    ((best_entry, e) if best_entry["direction"] == "library_only" else (None, None))
        if lo is not None and not (set(lo["library_item_ids"]) & set(other["library_item_ids"])):   # guard 2
            return e["identity"]
        if e["isrc"] and best_entry["isrc"] and e["isrc"] != best_entry["isrc"]:                 # guard 3
            return e["identity"]
        return best_entry["identity"]

    song_acc: dict[Ref, dict[str, Any]] = {}
    for diff_idx, d in enumerate(song_diffs):
        pair_id = d["_meta"]["pair"]
        lib_provider = d["_meta"]["containers"][d["_meta"]["library"]]["provider"]
        src_hash = {cid: c["snapshot_hash"] for cid, c in d["_meta"]["containers"].items()}
        for e in d["songs"]:
            ref = Ref("song", _merge_target(diff_idx, e))
            acc = song_acc.setdefault(ref, {"entry": e, "pairs": set(), "wanted": [], "playable": [], "tags": set(), "lib_provider": lib_provider, "hash": None})
            acc["pairs"].add(pair_id)
            acc["wanted"] += [c for c in e["wanted_in"] if c not in acc["wanted"]]
            acc["playable"] += [c for c in e["playable_in"] if c not in acc["playable"]]
            acc["tags"] |= set(e["tags"])
            # Pick the representative entry (`acc["entry"]`, source of `attrs["isrc"]`,
            # `e["provider_item_ids"]`, etc.) by identity rung FIRST, so it always
            # agrees with the winning `ref` above (an isrc: entry must win over a
            # key: entry regardless of score, or `attrs["isrc"]` would end up null
            # while `ref.identity` says `isrc:...`), then by score within the same
            # rung — this is exactly the original single-rung tie-break, unchanged
            # whenever every merged entry already shares one identity.
            cur_rung, new_rung = _identity_rung(acc["entry"]["identity"]), _identity_rung(e["identity"])
            if new_rung < cur_rung or (new_rung == cur_rung and e.get("score") and (acc["entry"].get("score") is None or e["score"]["score"] > acc["entry"]["score"]["score"])):
                acc["entry"] = e
            acc["hash"] = src_hash.get(e["wanted_in"][0]) if e["wanted_in"] else src_hash.get(d["_meta"]["library"])
    for ref, acc in song_acc.items():
        e = acc["entry"]
        src_adapter = _adapter_of(cfg, e["provider"]) if e["wanted_in"] else None
        lib_adapter = _adapter_of(cfg, acc["lib_provider"])
        # Identity promotion (§6.1, trap 6): a song's identity moves from
        # `key:<norm_key>` to `isrc:<isrc>` the first time a provider supplies an
        # ISRC for it. The diff always reports the CURRENT identity, so `ref` here
        # may be an isrc-based identity that has never been written to any note —
        # while a note for the very same recording already exists under the old
        # key-based identity. Recognise that by norm_key: if the currently-desired
        # ref is isrc-based and absent from `current`, but a song already exists
        # under the pre-ISRC `key:<norm_key>` identity for the same norm_key, that
        # existing note IS this song. Address every op this round at that existing
        # note (the only ref `find()`/`known` can actually resolve), and let the
        # `identity` attribute (always written, never omitted — system zone,
        # rewrite-to-exact) carry the new value onto it. One round later, the
        # backend's own `list()` reports the note under its new identity directly
        # (it reads the label, not a cache), so every subsequent sync sees a normal,
        # already-matched ref and this branch does not fire again for that song.
        real_ref = ref
        if ref.identity.startswith("isrc:") and ref not in current:
            old_ref = Ref("song", identity_of(None, e["norm_key"]))
            if old_ref in current:
                real_ref = old_ref
        cur = current.get(real_ref)
        score = e.get("score")
        # Merged before `direction` is derived, not after: a song that is library-only
        # in the pair being synced but source-only in a pair that is not would other-
        # wise be labelled `library_only` while still carrying a retained `wantedIn`.
        wanted_in = _merge_containers(cur.memberships.wanted_in if cur else (),
                                      tuple(Ref("source_container", c) for c in acc["wanted"]), live_wanted_ids)
        playable_in = _merge_containers(cur.memberships.playable_in if cur else (),
                                        tuple(Ref("library_container", c) for c in acc["playable"]))
        wanted, playable = bool(wanted_in), bool(playable_in)
        direction = "both" if wanted and playable else ("source_only" if wanted else "library_only")
        tags = sorted(acc["tags"] | ({INVALID_TAG} if ref.identity in inp.validate_flagged else set()))
        alb = e.get("album") or {}
        attrs: dict[str, Any] = {
            "identity": ref.identity, "isrc": e["isrc"], "title": e["title"], "artistNames": [a["name"] for a in e["artists"] if a.get("name")],
            "albumName": alb.get("name"), "releaseDate": alb.get("release_date"), "durationMs": e["duration_ms"], "normKey": e["norm_key"],
            "bpm": e.get("bpm"), "key": e.get("key"), "direction": direction, "pair": _merge_pairs(cur, set(acc["pairs"])), "addedAt": e.get("added_at"),
            "containerPosition": e.get("position"), "score": score["score"] if score else None, "tier": score["tier"] if score else None,
            "scoreBasis": _json.dumps(score["score_basis"], sort_keys=True, separators=(",", ":")) if score else None,
            "scoredAt": None, "snapshotHash": acc["hash"], "tag": tags,
        }
        if src_adapter and e["provider_item_ids"]:
            attrs[_id_label(src_adapter, "TrackId")] = e["provider_item_ids"]
            if alb.get("provider_album_id"):
                attrs[_id_label(src_adapter, "AlbumId")] = alb["provider_album_id"]
            artist_ids = [a["provider_artist_id"] for a in e["artists"] if a.get("provider_artist_id")]
            if artist_ids:
                attrs[_id_label(src_adapter, "ArtistId")] = artist_ids
        if e["library_item_ids"]:
            attrs[_id_label(lib_adapter, "TrackId")] = e["library_item_ids"]
            paths = [r["local_path"] for r in e["library_records"] if r.get("local_path")]
            if paths:
                attrs[_id_label(lib_adapter, "Path")] = paths
        if score:
            same = cur is not None and cur.attributes.get("score") == score["score"] and cur.attributes.get("tier") == score["tier"] \
                and cur.attributes.get("scoreBasis") == attrs["scoreBasis"] and cur.attributes.get("scoredAt")
            attrs["scoredAt"] = cur.attributes["scoredAt"] if same else inp.now
        album_ref = None
        if alb.get("name"):
            ident = album_identity(e["provider"], alb.get("provider_album_id"), alb["name"])
            if ident.startswith("name:") and normalize_title(alb["name"], ()) in albums_by_norm_name:
                ident = albums_by_norm_name[normalize_title(alb["name"], ())]
            album_ref = Ref("album", ident)
        artist_refs = []
        for art in e["artists"]:
            if not art.get("name"):
                continue
            for part in [art["name"]] if art.get("provider_artist_id") else _split_artists(art["name"]):
                artist_refs.append(Ref("artist", artist_identity(e["provider"], art.get("provider_artist_id"), part)))
        mem = Memberships(album=album_ref, artists=tuple(dict.fromkeys(artist_refs)),
                          wanted_in=wanted_in, playable_in=playable_in)
        links = inp.links.get(real_ref.identity, [])
        details = sync_details_html({**e, "direction": direction, "wanted_in": [r.identity for r in wanted_in], "tags": tags}, links, ref.identity in inp.validate_flagged)
        if cur is None:
            attrs = {**attrs, "status": "playable" if playable else "missing", "exclude": False}
            children = (SystemChild("Sync details", details, "text/html"), SystemChild("Links", _json.dumps({"links": []}), "application/json"))
            desired[real_ref] = Desired(real_ref, song_title(e), song_body_html({**e, "direction": direction}), attrs, mem, children, details, tags)
        else:
            desired[real_ref] = Desired(real_ref, cur.title, "", attrs, mem, (), details, tags)
            if cur.attributes.get("title") not in (None, e["title"]):
                stats.title_drift.append((real_ref, cur.attributes.get("title"), e["title"]))
            if score and cur.attributes.get("score") is not None and cur.attributes.get("score") != score["score"]:
                stats.score_deltas.append((real_ref, cur.attributes.get("score"), score["score"]))

    # ── operations: creates in dependency order, then updates ──
    ops: list[Op] = []
    order = {t: i for i, t in enumerate(_CREATE_ORDER)}
    new_refs = sorted((r for r in desired if r not in current), key=lambda r: (order[r.type], r.identity))
    deferred_container_memberships: list[tuple[Ref, Memberships]] = []
    for ref in new_refs:
        dz = desired[ref]
        if ref.type in V.CONTAINER_TYPES and dz.memberships != Memberships():
            # A source/library container pair each other (`paired`, trap 5): a
            # source container's Create names its library container and vice
            # versa, so whichever is created first would refuse — the target the
            # OTHER side needs cannot exist yet, this being a genuine mutual
            # dependency no creation order can satisfy on its own (unlike
            # album → artist, which `_CREATE_ORDER` above already fixes).
            # Create both with no membership, then pair them with a follow-up
            # `SetMemberships` once both are `known`.
            ops.append(Create(ref, dz.title, dz.body, dz.attributes, Memberships(), dz.children))
            deferred_container_memberships.append((ref, dz.memberships))
        else:
            ops.append(Create(ref, dz.title, dz.body, dz.attributes, dz.memberships, dz.children))
    for ref, mem in deferred_container_memberships:
        ops.append(SetMemberships(ref, mem))
    for ref in sorted((r for r in desired if r in current), key=lambda r: (order[r.type], r.identity)):
        dz, cur = desired[ref], current[ref]
        want = V.canonical_attributes(ref.type, V.system_attributes(ref.type, dz.attributes))
        have = V.canonical_attributes(ref.type, V.system_attributes(ref.type, cur.attributes))
        entry = inp.index.get(ref) or {}
        # Finding 2 (task-19-review.md): `system_hash` hashes attributes AND
        # memberships together (design spec §4.2, confirmed in `values.system_hash`),
        # so this mismatch check must gate BOTH kinds of hand-edit detection, not just
        # the attribute one below — computed once, outside `if want != have:`, so a
        # membership-only hand edit (e.g. an owner detaching a song's `~album`
        # relation, with every system attribute untouched) is still caught even
        # though it would never enter that block.
        hash_mismatch = bool(entry.get("hash")) and entry["hash"] != V.system_hash(ref.type, cur.attributes, cur.memberships)
        if want != have:
            hand: list[tuple[str, Any, Any]] = []
            if hash_mismatch:
                for k in sorted(set(want) | set(have)):
                    if have.get(k) != want.get(k):
                        hand.append((k, cur.attributes.get(k), dz.attributes.get(k)))
                        stats.hand_edits.append((ref, k, cur.attributes.get(k), dz.attributes.get(k)))
            ops.append(SetSystemAttributes(ref, V.system_attributes(ref.type, dz.attributes), tuple(hand)))
            if ref.type == "song" and sorted(cur.attributes.get("tag") or []) != dz.tags:
                stats.tag_changes.append((ref, sorted(cur.attributes.get("tag") or []), list(dz.tags)))
        if dz.memberships != cur.memberships:
            ops.append(SetMemberships(ref, dz.memberships))
            if hash_mismatch:
                # `PlanStats.hand_edits`'s shape (`(ref, key, old, new)`) has no
                # accommodation for a relation name (task-19-review.md's note on this
                # gap in the brief's own interface) — use a conventionally-named key,
                # `"membership:<relation>"`, with old/new as the sorted target `Ref`
                # keys for that one relation, so the report shows exactly which
                # memberships were removed or added before the overwrite, same shape
                # the attribute entries already use.
                cur_rel, want_rel = cur.memberships.by_relation(), dz.memberships.by_relation()
                for rel in sorted(set(cur_rel) | set(want_rel)):
                    old_targets = sorted(r.key() for r in cur_rel.get(rel, ()))
                    new_targets = sorted(r.key() for r in want_rel.get(rel, ()))
                    if old_targets != new_targets:
                        stats.hand_edits.append((ref, f"membership:{rel}", old_targets, new_targets))
        if ref.type == "song":
            if dz.details is not None and entry.get("details_hash") != _details_hash(dz.details):
                ops.append(SetSystemNote(ref, "Sync details", dz.details))
            if dz.memberships.playable_in:
                adv = sync_advance_to_playable({"status": cur.attributes.get("status")})
                if adv is not None:
                    lib = dz.memberships.playable_in[0].identity
                    ops.append(SetStatus(ref, "playable", "agent", {}, f"row found in library container {lib}"))
                    stats.status_advances.append(ref)
    return ops, desired, stats


def _split_artists(raw: str) -> list[str]:
    """Normalised-name adoption at creation (§6.1): a compound credit becomes one artist note per name."""
    import re
    parts = re.split(r",|&|/|\bx\b|\band\b|\b(?:feat|ft|featuring)\b\.?", raw, flags=re.IGNORECASE)
    out = [p.strip() for p in parts if p.strip() and normalize_artists(p)]
    return out or [raw]


class IndexObserver:
    """Writes the index entry right after each create and after every applied operation (§8)."""

    def __init__(self, index: "Index", desired: dict[Ref, Desired]):
        self.index, self.desired = index, desired

    def _put(self, ref: Ref, note_id: str, children: dict[str, str] | None = None) -> None:
        dz = self.desired[ref]
        entry = self.index.get(ref) or {}
        self.index.put(ref, note_id, V.system_hash(ref.type, dz.attributes, dz.memberships), dz.tags, children if children is not None else entry.get("children", {}))
        if dz.details is not None:
            self.index.set_field(ref, "details_hash", _details_hash(dz.details))
        if ref.type == "song" and "status" in dz.attributes:
            self.index.set_field(ref, "status", dz.attributes["status"])
        new_identity = dz.attributes.get("identity")
        if new_identity and new_identity != ref.identity:
            # Identity promotion (trap 6): `ref` is the only key `find()` can
            # actually resolve this round (see build_plan's `real_ref`), but the
            # NEXT sync's diff will compute `new_identity` directly and find it
            # already present in `current` — a completely ordinary matched ref by
            # then, needing no promotion logic at all. Alias the index entry under
            # that future key too, right now, so that ordinary round's hand-edit
            # detection has a hash to compare against instead of finding a blank
            # entry and silently skipping the check for one sync.
            alias = Ref(ref.type, new_identity)
            self.index.entries[alias.key()] = dict(self.index.entries[ref.key()])
        self.index.save()

    def created(self, op: Create, note_id: str, children: dict[str, str]) -> None:
        self._put(op.ref, note_id, children)

    def applied(self, result: OpResult) -> None:
        op = result.op
        if isinstance(op, Delete):
            if result.action == "deleted":
                # §7.1: automatic index cleanup — the entry and any identity-promotion
                # alias (`_put` copies an entry under its future key) naming this note.
                doomed = [k for k, e in self.index.entries.items() if k == op.ref.key() or (result.note_id and e.get("note_id") == result.note_id)]
                for k in doomed:
                    self.index.entries.pop(k, None)
                self.index.save()
            return
        if isinstance(op, Create) or isinstance(op, SetView) or result.action in ("refused",):
            return
        if result.note_id and op.ref in self.desired and op.ref != LIBRARY_REF:
            if isinstance(op, SetStatus):
                self.index.set_field(op.ref, "status", op.status)
                self.index.save()
            elif isinstance(op, (SetSystemAttributes, SetMemberships, SetSystemNote)):
                self._put(op.ref, result.note_id if not isinstance(op, SetSystemNote) else (self.index.note_id_for(op.ref) or result.note_id))
