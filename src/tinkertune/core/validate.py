"""Schema and state enforcement over the library (§9.5). Reports; never writes.

Two checks here exist to mitigate a known, accepted gap in `core/plan.build_plan`
(Task 19/20): a song wanted *only* via a now-disabled tag-mapping container (or a
now-disabled pair) is never revisited by `build_plan`, because `build_plan` only
ever looks at the songs named in THIS run's diffs — it never enumerates existing
song notes whose desired membership set shrank. That leaves the song's mapped
`tag` value and its `wantedIn` membership stale indefinitely; `sync` cannot repair
it (fixing `build_plan` properly needs it to read beyond the diff, which is a
design extension out of scope for this cycle). `stale-mapped-tag` and
`stale-wanted-membership` below are the reporting mitigation: they tell the owner
exactly which song and why, so sync's own silence does not go unnoticed.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from tinkertune.config.records import wanted_containers
from tinkertune.config.titles import canonical_config_titles
from tinkertune.core import features as F
from tinkertune.core.features import Capability
from tinkertune.core.links import validate_link
from tinkertune.core.plan import INVALID_TAG
from tinkertune.core.records import Record
from tinkertune.core.state_machine import STATES, is_owner_edge
from tinkertune.core.values import CONTAINER_TYPES, CONTENT_TYPES
from tinkertune.providers.snapshot import utcnow_iso
from tinkertune.state.atomic import atomic_write_text
from tinkertune.state.paths import StatePaths

DIRECTIONS = ("source_only", "both", "library_only")
TIERS = ("A", "B", "C", "D")
REQUIRED = {"song": ("identity", "title", "direction", "status"), "album": ("identity", "albumName"), "artist": ("identity", "artistName"),
            "source_container": ("identity", "provider", "providerRole", "containerNoun", "containerId", "containerName"),
            "library_container": ("identity", "provider", "providerRole", "containerNoun", "containerId", "containerName")}
VIEW_LABELS = {"songs": {"viewType": "table"}, "albums": {"viewType": "table"}, "artists": {"viewType": "table"},
               "sourceContainers": {"viewType": "table"}, "libraryContainers": {"viewType": "table"},
               "pipeline": {"viewType": "table", "board:groupBy": "status", "searchString": None}}
VIEW_FORBIDDEN_LABELS = {"pipeline": ("hidePromotedAttributes",)}   # hides every table column


SEVERITIES = ("finding", "warning", "info")      # Cycle 2 §10.1–10.3 (plan decision D11)


@dataclass
class Finding:
    ref: str
    check: str
    message: str
    severity: str = "finding"

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def blocking(findings: list["Finding"]) -> list["Finding"]:
    """Only `finding`-severity rows exit 4 and flag a song."""
    return [f for f in findings if f.severity == "finding"]


@dataclass
class ValidateContext:
    records: dict[str, list[Record]]
    config: Any
    capabilities: frozenset[Capability]
    version: str | None
    recorded_version: str | None
    roles_labels: dict[str, dict[str, str]]
    links_reader: Callable[[Record], Any]
    parents_reader: Callable[[str], set[str]]
    note_ids: dict[str, str]                      # type:identity key → note id, for clone checks
    index_status: dict[str, str]                  # song identity → status last written by the tool
    roles: dict[str, str]
    config_titles: dict[str, tuple[str, str, str]]  # note id → (type, current title, canonical title)


def context_from_session(session) -> ValidateContext:
    records = {t: session.backend.list(t) for t in CONTENT_TYPES}
    idx_status = {k.split(":", 1)[1]: e.get("status") for k, e in (session.index.entries.items() if session.index else []) if k.startswith("song:") and e.get("status")}
    return ValidateContext(records=records, config=session.config, capabilities=session.library.capabilities, version=session.library.version,
                           recorded_version=session.marker.backend_version if session.marker else None,
                           roles_labels=session.backend.tool_note_labels(), links_reader=session.backend.read_links,
                           parents_reader=session.backend.parents_of,
                           note_ids={f"{t}:{r.identity}": r.note_id for t in records for r in records[t]}, index_status=idx_status,
                           roles=session.library.roles, config_titles=canonical_config_titles(session.backend))


def run_checks(ctx: ValidateContext) -> list[Finding]:
    out: list[Finding] = []
    add = lambda ref, check, msg: out.append(Finding(ref, check, msg))  # noqa: E731
    by_isrc: dict[str, list[str]] = {}
    for t, recs in ctx.records.items():
        for r in recs:
            ref = f"{t} {r.identity}"
            for k in REQUIRED[t]:
                if r.attributes.get(k) in (None, "", []):
                    add(ref, "required-attribute", f"missing {k!r}")
            if not r.has_template:
                add(ref, "no-template", "note has no ~template relation")
            for name in r.inheritable_labels:
                add(ref, "inheritable-label", f"label {name!r} is inheritable; no label may be")
            if t in CONTAINER_TYPES and r.attributes.get("providerRole") not in ("source", "library"):
                add(ref, "container-noun-key", "container is not keyed by providerRole (source|library)")
            if t == "song":
                _song(ctx, r, ref, add, by_isrc)
    for isrc, refs in by_isrc.items():
        if len(refs) > 1:
            for ref in refs:
                add(ref, "duplicate-isrc", f"ISRC {isrc} is claimed by {len(refs)} notes: {', '.join(refs)}")

    # ── mitigation for the accepted build_plan gap (see module docstring) ──
    # Every container any currently-enabled pair still wants, and every tag value
    # any currently-enabled tag mapping still produces. `build_plan` only ever
    # looks at songs named in THIS run's diffs, which never include a container
    # that dropped out of `wanted_containers` (pair disabled, or its tag mapping
    # disabled/removed) — so a song whose *only* route to being wanted was that
    # container keeps its stale `tag` value and its stale `wantedIn` membership
    # forever. `wanted_containers` may itself append to `ctx.config.problems`
    # (e.g. a tag mapping whose ~container is gone) — calling it here, before the
    # `config-problem` loop below reads that list, means any such problem is
    # reported too, not swallowed.
    live_wanted_identities: set[str] = set()
    enabled_tag_values: set[str] = set()
    for pair in ctx.config.enabled_pairs():
        for w in wanted_containers(ctx.config, pair, ctx.records.get("source_container", [])):
            live_wanted_identities.add(f"{w.ref.provider.name}:{w.ref.container_id}")
            enabled_tag_values.update(w.tag_values)
    # Fix round 1 (follow-up): `wanted_containers` cannot attribute a tag value to a
    # pair at all when its mapping's `~container` note hasn't been created/synced
    # yet — it has no source_container Record to hang the tag on, so it reports the
    # broken reference as its own `config-problem` (below) and moves on. That is a
    # DIFFERENT condition from a disabled pair or mapping — a not-yet-created
    # container is not evidence the mapping stopped applying — so it must not also
    # make every song already carrying that tag value look stale. Recover exactly
    # those tag values here: enabled, naming a container `wanted_containers` could
    # not resolve against `ctx.records["source_container"]`, but still targeting a
    # currently-enabled pair by the identical pair-targeting rule `wanted_containers`
    # itself applies (necessarily duplicated here, narrowly — `wanted_containers`
    # drops this exact fact on the floor rather than returning it, and recovering it
    # needs no NEW rule, only the one it already has).
    enabled_pair_ids = {p.note_id for p in ctx.config.enabled_pairs()}
    known_container_note_ids = {r.note_id for r in ctx.records.get("source_container", [])}
    for m in ctx.config.tag_mappings:
        if not m.enabled or m.tag_value in enabled_tag_values or m.container_note_id in known_container_note_ids:
            continue
        target_pair = m.pair_note_id or (next(iter(enabled_pair_ids)) if len(enabled_pair_ids) == 1 else None)
        if target_pair in enabled_pair_ids:
            enabled_tag_values.add(m.tag_value)
    for r in ctx.records.get("song", []):
        ref = f"song {r.identity}"
        for tag in (r.attributes.get("tag") or []):
            if tag != INVALID_TAG and tag not in enabled_tag_values:
                add(ref, "stale-mapped-tag",
                    f"tag {tag!r} is not produced by any currently-enabled pair's tag mapping; likely left over "
                    "from a mapping (or its pair) that was since disabled or removed. `tinkertune sync` does not "
                    "revisit a song whose only route to being wanted was that mapping (an accepted limitation, not "
                    "a bug) — this will not self-heal. Review by hand: either re-enable the mapping/pair, or clear "
                    "the stale tag.")
        for w in r.memberships.wanted_in:
            if w.identity not in live_wanted_identities:
                add(ref, "stale-wanted-membership",
                    f"wantedIn membership to source container {w.identity!r} is not among any currently-enabled "
                    "pair's or tag mapping's wanted containers; the pair or mapping that justified it was disabled "
                    "or removed. `tinkertune sync` will not revisit this song to clear the membership (an accepted "
                    "limitation, not a bug) — review by hand.")

    for role, want in VIEW_LABELS.items():
        have = ctx.roles_labels.get(role)
        if have is None:
            continue
        for name, value in want.items():
            if name not in have or (value is not None and have[name] != value):
                add(f"view {role}", "view-label-missing", f"tool-owned view lost label #{name}" + (f"={value}" if value else "") + "; run `tinkertune setup --refresh-views`")
    for role, names in VIEW_FORBIDDEN_LABELS.items():
        have = ctx.roles_labels.get(role)
        for name in names:
            if have is not None and name in have:
                add(f"view {role}", "view-label-stale", f"tool-owned view still carries #{name}; run `tinkertune setup --refresh-views`")
    if ctx.recorded_version and ctx.version and ctx.recorded_version != ctx.version:
        add("TINKERTUNE.md", "version-drift", f"running backend version {ctx.version} differs from the recorded {ctx.recorded_version}")
    for p in ctx.config.problems:
        add("configuration", "config-problem", p)
    for nid, (type_, current, want) in ctx.config_titles.items():
        if current != want:
            add(f"{type_} {nid}", "config-title-drift", f"title {current!r} should be {want!r}; run `tinkertune setup --refresh-views`")
    for pair in ctx.config.pairs.values():
        for role, ref_ in (("source", pair.source), ("library", pair.library)):
            if role not in ref_.provider.roles:
                add(f"pair {pair.pair_id}", "pair-role", f"provider {ref_.provider.name!r} cannot play role {role!r}")
    enabled = ctx.config.enabled_pairs()
    for m in ctx.config.tag_mappings:
        if m.enabled and m.pair_note_id is None and len(enabled) != 1:
            add(f"tag mapping {m.note_id}", "tag-mapping-no-pair", "no ~pair and not exactly one enabled pair; the want cannot be measured")
    if F.enabled("tree.clones", ctx.capabilities):
        home = ctx.roles.get("songs")
        for r in ctx.records["song"]:
            if not r.note_id:
                continue
            parents = ctx.parents_reader(r.note_id) - ({home} if home else set())
            expected = {ctx.note_ids[t.key()] for t in r.memberships.targets() if t.key() in ctx.note_ids and t.type != "library"}
            for p in expected - parents:
                add(f"song {r.identity}", "relation-without-clone", f"relation to note {p} has no clone branch")
            for p in parents - expected:
                add(f"song {r.identity}", "clone-without-relation", f"clone under note {p} has no relation")
    out.sort(key=lambda f: (f.ref, f.check, f.message))
    return out


def _song(ctx: ValidateContext, r: Record, ref: str, add, by_isrc) -> None:
    a = r.attributes
    status = a.get("status")
    if status is not None and status not in STATES:
        add(ref, "enum-value", f"status {status!r} is not one of {', '.join(STATES)}")
    if a.get("direction") not in (None, *DIRECTIONS):
        add(ref, "enum-value", f"direction {a.get('direction')!r} not in {DIRECTIONS}")
    if a.get("tier") not in (None, *TIERS):
        add(ref, "enum-value", f"tier {a.get('tier')!r} not in {TIERS}")
    if status == "unavailable" and (not a.get("recheckAfter") or not (a.get("statusNote") or "").strip()):
        add(ref, "state-invariant", "status unavailable requires statusNote and recheckAfter")
    if a.get("exclude") is True and not (a.get("excludeReason") or "").strip():
        add(ref, "state-invariant", "exclude requires excludeReason")
    if r.memberships.playable_in and status not in ("playable", "unavailable", None):
        add(ref, "state-invariant", f"row is in a library container but status is {status!r}; run sync or `tinkertune transition`")
    if a.get("isrc"):
        by_isrc.setdefault(a["isrc"], []).append(ref)
    last = ctx.index_status.get(r.identity)
    if last and status in STATES and status != last and not is_owner_edge(last, status):
        add(ref, "illegal-status-edit", f"status moved {last} → {status} by hand; that is not an owner edge (board drag?)")
    doc = ctx.links_reader(r) if r.system_children.get("Links") else None
    if doc is not None:
        if not doc.ok:
            add(ref, "links-unparseable", doc.error or "Links note does not parse")
        else:
            for i, link in enumerate(doc.links):
                for err in validate_link(link):
                    add(ref, "link-malformed", f"links[{i}]: {err}")
            if status == "sourced" and not any(l.get("status") == "candidate" for l in doc.links):
                add(ref, "state-invariant", "status sourced but no link has status candidate")


def write_findings(paths: StatePaths, findings: list[Finding]) -> Path:
    p = paths.state_dir / "validate-findings.json"
    flagged = sorted({f.ref.split(" ", 1)[1] for f in blocking(findings) if f.ref.startswith("song ")})
    atomic_write_text(p, json.dumps({"generated_at": utcnow_iso(), "flagged": flagged, "findings": [f.as_dict() for f in findings]}, indent=1) + "\n")
    return p


def load_flagged(paths: StatePaths | None) -> set[str]:
    if paths is None:
        return set()
    p = paths.state_dir / "validate-findings.json"
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text(encoding="utf-8")).get("flagged", []))
    except ValueError:
        return set()
