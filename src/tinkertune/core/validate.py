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
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from tinkertune.config.records import wanted_containers
from tinkertune.config.titles import canonical_config_titles
from tinkertune.core import criteria as C
from tinkertune.core import family as FAM
from tinkertune.core import features as F
from tinkertune.core import prune as P
from tinkertune.core.containers import ContainerResolver
from tinkertune.core.features import Capability
from tinkertune.core.links import validate_link
from tinkertune.core.plan import INVALID_TAG
from tinkertune.core.records import Record, container_identity
from tinkertune.core.render import extract_dashboard_data
from tinkertune.core import sources as SRC
from tinkertune.core import snapshots as SNAP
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
    snapshots: list = ()                            # list[ContainerSnap] (Cycle 2 §10)
    manifest_crate_ids: "frozenset[str] | None" = None
    allow_large_expansion: bool = False
    library_provider: "str | None" = None
    missing_snapshots: list = ()                    # identities with no snapshot file (Cycle 2 §10)
    roles_shapes: dict = field(default_factory=dict)   # role → {type, mime, labels, relations} (design 2026-10-20 §7)
    body_reader: "Callable[[str], str | None] | None" = None


def context_from_session(session, allow_large_expansion: bool = False) -> ValidateContext:
    records = {t: session.backend.list(t) for t in CONTENT_TYPES}
    idx_status = {k.split(":", 1)[1]: e.get("status") for k, e in (session.index.entries.items() if session.index else []) if k.startswith("song:") and e.get("status")}
    if session.paths:
        snapshots, manifest_crate_ids, missing_snapshots = SNAP.load_all_snapshots(session.paths, session.config, records["source_container"])
    else:
        snapshots, manifest_crate_ids, missing_snapshots = [], None, []
    enabled = session.config.enabled_pairs()
    library_provider = enabled[0].library.provider.name if enabled else None
    shapes = session.backend.tool_note_shapes()
    roles_labels = {role: shape["labels"] for role, shape in shapes.items()} if shapes else session.backend.tool_note_labels()
    return ValidateContext(records=records, config=session.config, capabilities=session.library.capabilities, version=session.library.version,
                           recorded_version=session.marker.backend_version if session.marker else None,
                           roles_labels=roles_labels, links_reader=session.backend.read_links,
                           parents_reader=session.backend.parents_of,
                           note_ids={f"{t}:{r.identity}": r.note_id for t in records for r in records[t]}, index_status=idx_status,
                           roles=session.library.roles, config_titles=canonical_config_titles(session.backend),
                           snapshots=snapshots, manifest_crate_ids=manifest_crate_ids, allow_large_expansion=allow_large_expansion,
                           library_provider=library_provider, missing_snapshots=missing_snapshots,
                           roles_shapes=shapes, body_reader=session.backend.read_body)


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
    # R29 ("no reader may assume a stored identity is canonical"): a song's `wantedIn`
    # membership identity is derived at read time from the TARGET note's own stored
    # `identity` label (`backends/trilium/backend.py:387-399`; `FakeBackend._record()`
    # mirrors it), which during the container-identity migration window may still carry
    # the pre-R29 notation even though its (provider, noun, containerId) triple is
    # unchanged. Comparing that against the CANONICAL string alone (as this used to)
    # made every such membership look stale. Resolve each wanted container through the
    # same `ContainerResolver` R29 built for `in:` (`core/criteria.py`'s `IndexContext`
    # does the identical `frozenset(i for h in hits for i in h.identities)` test) and
    # compare against the whole equivalence group — the survivor's identity plus every
    # superseded notation it absorbed — not the canonical rendering alone.
    container_resolver = ContainerResolver.from_records(ctx.records.get("source_container", []))
    live_wanted_identities: set[str] = set()
    enabled_tag_values: set[str] = set()
    for pair in ctx.config.enabled_pairs():
        for w in wanted_containers(ctx.config, pair, ctx.records.get("source_container", [])):
            canonical = container_identity(w.ref.provider.name, w.ref.noun, w.ref.container_id)
            entry = next((n for n in container_resolver.entries
                          if n.provider == w.ref.provider.name and n.noun == w.ref.noun and n.container_id == w.ref.container_id), None)
            live_wanted_identities.update(entry.identities if entry is not None else (canonical,))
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

    # ── Cycle 2 §10 (Ruling R22: three helpers, one `expansion`) ──
    rules = list(getattr(ctx.config, "crate_rules", []))
    universe = [r for r in ctx.records.get("song", []) if r.memberships.wanted_in or r.memberships.playable_in]
    expansion = FAM.expand_rules(FAM.rule_specs(rules), universe, ctx.allow_large_expansion)
    out += _cycle2_rule_findings(ctx, expansion)
    out += _cycle2_container_findings(ctx, expansion, rules)
    out += _cycle2_library_findings(ctx)
    out += _container_identity_findings(ctx.records)
    out += _sources_widget_findings(ctx)

    out.sort(key=lambda f: (f.ref, f.check, f.message))
    return out


# ── Cycle 2 §10 (Ruling R22) ──────────────────────────────────────────────────
# `core.crates` is deliberately NOT imported here, at the module top or anywhere
# else: `core.crates` imports `core.sync`, which imports this module. It was a dead
# import before the extraction and stays gone.

CODE_TO_CHECK = {"criteria-syntax": "criteria-syntax", "ceiling": "expansion-ceiling", "collision": "crate-name-collision",
                 "over-length": "crate-name-length", "empty-name": "crate-name-length", "no-tags": "family-no-tags",
                 "matchmode-on-simple": "matchmode-on-simple"}


def _zero_match_findings(ctx: ValidateContext, expansion, idx) -> list[Finding]:
    """A rule that matches nothing is almost always a mistake the owner wants to hear
    about — a typo'd tag, self-contradicting criteria, a container renamed out from under
    an `in:` — and it is otherwise completely silent: the rule plans, applies, and
    creates an empty crate. Ported from the main branch's `rule-zero-matches`, which
    cycle-2 had no equivalent of.

    Reported once per RULE, never once per generated crate: a family whose prefix matched
    one unexpected tag expands to many crates, most of them legitimately empty, and the
    mistake belongs to the rule. `expansion.crates` already holds only enabled rules'
    crates, so a disabled rule is not accused of anything."""
    playable = [s for s in ctx.records.get("song", []) if s.memberships.playable_in]
    if not playable:
        # Nothing is playable yet: that is the library's state, not a defect in any rule.
        # Reporting it here would fire on every rule of a fresh setup.
        return []
    by_rule: dict[str, list] = {}
    for crate in expansion.crates:
        by_rule.setdefault(crate.rule, []).append(crate)
    out: list[Finding] = []
    for rule, crates in sorted(by_rule.items()):
        if any(C.evaluate_criteria(c.criteria, song, idx) for c in crates for song in playable):
            continue
        out.append(Finding(f"crate_rule {rule}", "rule-zero-matches",
                           f"rule {rule!r} matches none of the {len(playable)} playable song(s) in the library; "
                           f"`crates apply` would create {len(crates)} empty crate(s)", "warning"))
    return out


def _cycle2_rule_findings(ctx: ValidateContext, expansion) -> list[Finding]:
    """Everything reported against a `crate_rule`: expansion problems, unresolvable `in:`
    references, and the rule half of the ~generatedCrate ⇄ ~generatedBy agreement."""
    rules = list(getattr(ctx.config, "crate_rules", []))
    out: list[Finding] = [Finding(f"crate_rule {p.rule}", CODE_TO_CHECK.get(p.code, "crate-rule-schema"),
                                  p.message + "".join(f" — {c}" for c in p.choices), p.severity)
                          for p in expansion.problems]
    containers = ctx.records.get("source_container", []) + ctx.records.get("library_container", [])
    try:
        idx = C.IndexContext.build(ContainerResolver.from_records(containers), [c.criteria for c in expansion.crates])
    except C.CriteriaReferenceError as exc:
        by_text = {C.render(ref): msg for ref, msg in exc.problems}
        # Final review M6: one bad `in:` in a 64-crate family would otherwise emit 64
        # identical rows — the reference belongs to the RULE, not to each expanded crate.
        seen: set[tuple[str, str]] = set()
        for crate in expansion.crates:
            for ref in C.in_references(crate.criteria):
                text = C.render(ref)
                if text in by_text and (crate.rule, text) not in seen:
                    seen.add((crate.rule, text))
                    out.append(Finding(f"crate_rule {crate.rule}", "criteria-reference", by_text[text]))
    else:
        out.extend(_zero_match_findings(ctx, expansion, idx))
    lc_by_note = {r.note_id: r for r in ctx.records.get("library_container", []) if r.note_id}
    for r in rules:
        for nid in r.relations.get("generatedCrate", ()):
            c = lc_by_note.get(nid)
            if c is None:
                out.append(Finding(f"crate_rule {r.identity}", "generated-crate-link",
                                   f"~generatedCrate names note {nid}, which is not a library container note (deleted or wrong type)"))
            elif c.memberships.generated_by is None or c.memberships.generated_by.identity != r.identity:
                out.append(Finding(f"crate_rule {r.identity}", "generated-crate-link",
                                   f"~generatedCrate names {nid} ({c.identity}) but that container's ~generatedBy is "
                                   f"{c.memberships.generated_by.identity if c.memberships.generated_by else 'absent'}"))
    return out


def _cycle2_container_findings(ctx: ValidateContext, expansion, rules: list[Record]) -> list[Finding]:
    """Everything reported against a `library_container`: the container half of the
    ~generatedBy agreement, plus stranding and adoption."""
    out: list[Finding] = []
    rule_by_identity = {r.identity: r for r in rules}
    for c in ctx.records.get("library_container", []):
        gb = c.memberships.generated_by
        if gb is not None and c.note_id and gb.identity in rule_by_identity and c.note_id not in rule_by_identity[gb.identity].relations.get("generatedCrate", ()):
            out.append(Finding(f"library_container {c.identity}", "generated-crate-link",
                               f"~generatedBy names rule {gb.identity!r} but the rule's ~generatedCrate does not name {c.note_id}"))
    # Final review M7: stranding and adoption are claims ABOUT the expansion. A blocking
    # problem (ceiling, collision, over-length, syntax) collapses `expansion.crates` to
    # `[]`, which would otherwise report every one of that rule's containers as stranded
    # beside the real finding. Ruling R14 already stops every consumer planning or writing
    # over a partial expansion; say nothing here rather than something false.
    if expansion.blocking():
        return out
    enabled_specs = {s.identity for s in FAM.rule_specs(rules) if s.enabled}
    claims = {(c.rule, c.segments) for c in expansion.crates if c.rule in enabled_specs}
    names = {FAM.normalized_name(c.name) for c in expansion.crates}
    for c in ctx.records.get("library_container", []):
        # Final review M6: the `and`/`or` precedence below is the intended one; parenthesised
        # so that stays obvious — a container of another provider, or of another noun, is
        # not this library's crate.
        if (ctx.library_provider and c.attributes.get("provider") != ctx.library_provider) or c.attributes.get("containerNoun") != "crate":
            continue
        gb = c.memberships.generated_by
        segs = tuple(str(x) for x in (c.attributes.get("segments") or ()))
        if gb is not None and (gb.identity, segs) not in claims:
            out.append(Finding(f"library_container {c.identity}", "stranded-container",
                               f"generated container is no longer claimed by any enabled rule's expansion (~generatedBy {gb.identity}); "
                               "`tinkertune prune plan` will list it", "warning"))
            if ctx.manifest_crate_ids is not None and str(c.attributes.get("containerId")) in ctx.manifest_crate_ids:
                out.append(Finding(f"library_container {c.identity}", "stranded-crate",
                                   "the crate still exists in the library provider and no active rule claims it; deleting it there is out of scope for Cycle 2", "warning"))
        if gb is None and FAM.normalized_name(str(c.attributes.get("containerName") or c.title)) in names:
            out.append(Finding(f"library_container {c.identity}", "adoption-candidate",
                               f"crate {c.attributes.get('containerName')!r} matches an expanded rule crate but lacks ~generatedBy; "
                               "`crates apply --adopt` would take it over", "warning"))
    return out


def _container_identity_findings(records: dict[str, list[Record]]) -> list[Finding]:
    """R29's four checks, over EVERY container of every provider and noun.

    Deliberately not folded into `_cycle2_container_findings`, which filters to this
    library's crates — that excludes the library pseudo-container and every source
    container, and all of them carry an identity that has to render their own triple.
    """
    out: list[Finding] = []
    groups: dict[tuple[str, str, str, str], list[Record]] = {}
    by_identity: dict[tuple[str, str], list[Record]] = {}
    for type_ in ("source_container", "library_container"):
        for r in sorted(records.get(type_, []), key=lambda r: (r.identity, r.note_id or "")):
            ref = f"{type_} {r.identity}"
            by_identity.setdefault((type_, r.identity), []).append(r)
            a = r.attributes
            provider, noun, cid = a.get("provider"), a.get("containerNoun"), a.get("containerId")
            if not provider or not noun or cid in (None, ""):
                continue        # `required-attribute` already reports an incomplete triple
            groups.setdefault((type_, str(provider), str(noun), str(cid)), []).append(r)
            target = container_identity(str(provider), str(noun), str(cid))
            if target != r.identity:
                out.append(Finding(ref, "container-identity-drift",
                                   f"stored identity does not render this container's own triple "
                                   f"({provider}, {noun}, {cid}): expected {target!r}; "
                                   "`tinkertune reidentify plan` will list it"))
    for (type_, provider, noun, cid), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        with_snapshot = [m for m in members if m.attributes.get("snapshotHash")]
        ids = ", ".join(m.identity for m in members)
        if len(with_snapshot) == 1:
            # Fix 1d: this used to promise unconditionally that `prune plan` would list the
            # superseded notes — false whenever none of prune's reasons happens to classify
            # one (e.g. a husk with no `generatedBy` and no `snapshotHash`; see the
            # container-identity migration runbook's step 4/6b). Say what is actually true:
            # prune removes a superseded note only once some enabled rule still claims it,
            # and name the fallback instead of promising a result prune cannot guarantee.
            out.append(Finding(f"{type_} {with_snapshot[0].identity}", "superseded-container",
                               f"({provider}, {noun}, {cid}) is carried by {len(members)} notes ({ids}); "
                               f"{with_snapshot[0].identity!r} holds the snapshot and the rest are superseded. "
                               "`tinkertune prune` removes a superseded note once some enabled rule still claims "
                               "it — `prune plan` will list it then — but a superseded note not currently claimed "
                               "by any prune reason is not listed there; any such remainder must be deleted by "
                               "explicit note id (`tinkertune prune apply <note-id> --yes`)", "warning"))
        else:
            out.append(Finding(f"{type_} {members[0].identity}", "container-identity-conflict",
                               f"({provider}, {noun}, {cid}) is carried by {len(members)} notes ({ids}) and "
                               f"{len(with_snapshot)} of them hold a snapshot, so the surviving note cannot be "
                               "chosen by evidence; container references to it stay ambiguous until one is "
                               "removed by hand"))
    for (type_, identity), members in sorted(by_identity.items()):
        if len(members) > 1:
            out.append(Finding(f"{type_} {identity}", "duplicate-identity",
                               f"identity {identity!r} is claimed by {len(members)} notes "
                               f"({', '.join(m.note_id or '?' for m in members)}); the index is keyed on it, so "
                               "one note's entry silently shadows the other"))
    return out


def _sources_widget_findings(ctx: ValidateContext) -> list[Finding]:
    """Design 2026-10-20 §7: four report-only warnings on the Sources dashboard's three
    notes. Skipped entirely when the backend reports no note shapes."""
    if not ctx.roles_shapes:
        return []
    remedy = "; run `tinkertune setup --refresh-views`"
    out: list[Finding] = []
    for role, (want_type, want_mime) in SRC.SOURCES_NOTE_SHAPES.items():
        ref = f"widget {SRC.SOURCES_TITLES[role]}"
        shape = ctx.roles_shapes.get(role)
        if shape is None:
            out.append(Finding(ref, "sources-widget-shape", f"tool-owned note is missing{remedy}", "warning"))
        elif shape.get("type") != want_type or (want_mime is not None and shape.get("mime") != want_mime):
            want = f"type {want_type!r}" + (f" mime {want_mime!r}" if want_mime else "")
            out.append(Finding(ref, "sources-widget-shape",
                               f"note is type {shape.get('type')!r} mime {shape.get('mime')!r}; expected {want}{remedy}", "warning"))
    src = ctx.roles_shapes.get(SRC.SOURCES_ROLE)
    view_id, script_id = ctx.roles.get(SRC.SOURCES_VIEW_ROLE), ctx.roles.get(SRC.SOURCES_SCRIPT_ROLE)
    if src is not None and view_id:
        have = src.get("relations", {}).get("renderNote", [])
        if have != [view_id]:
            out.append(Finding(f"widget {SRC.SOURCES_TITLES[SRC.SOURCES_ROLE]}", "sources-widget-relation",
                               f"~renderNote is {have or 'absent'}; it must point at the Sources view note {view_id}{remedy}", "warning"))
    if SRC.SOURCES_SCRIPT_ROLE in ctx.roles_shapes and view_id and script_id and ctx.parents_reader(script_id) != {view_id}:
        out.append(Finding(f"widget {SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE]}", "sources-widget-nesting",
                           f"must be a direct child of the Sources view note {view_id} and of nothing else{remedy}", "warning"))
    if SRC.SOURCES_VIEW_ROLE in ctx.roles_shapes and view_id and ctx.body_reader is not None:
        try:
            extract_dashboard_data(ctx.body_reader(view_id) or "")
        except ValueError as exc:
            out.append(Finding(f"widget {SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE]}", "sources-widget-data",
                               f"embedded data block does not parse ({exc}); run `tinkertune sync`{remedy}", "warning"))
    return out


def _cycle2_library_findings(ctx: ValidateContext) -> list[Finding]:
    """Everything reported against the snapshots or the library as a whole: identity drift,
    key notation, the owner-immunity count and missing snapshot files."""
    out: list[Finding] = []
    if ctx.snapshots:
        derived = P.recompute(list(ctx.snapshots))
        for s in ctx.records.get("song", []):
            if s.identity not in derived.identities and s.attributes.get("normKey") in derived.norm_keys:
                out.append(Finding(f"song {s.identity}", "identity-drift",
                                   f"stored identity is not derived by any loaded snapshot under current rules while its recording still is "
                                   f"(normKey {s.attributes.get('normKey')!r}): superseded identity; `tinkertune prune plan` will list it"))
        for snap in ctx.snapshots:
            if snap.role != "library":
                continue
            bad = [str(r.get("key")) for r in snap.records if r.get("key") not in (None, "") and C.canonical_camelot(str(r.get("key"))) is None]
            if bad:
                # Controller ruling R19: a WARNING, not a finding — §4.2 already degrades
                # a `key` comparison on such a value to UNKNOWN safely, and an exit 4 that
                # persists until the owner repairs provider-side data would make `validate`
                # useless as a gate. That severity ruling stands; its stated reason does not.
                #
                # R19 justified the warning with "a non-Camelot key notation is a provider
                # preference, not corrupt data", and this check printed the matching remedy:
                # switch the provider's key notation preference to Camelot. Both were wrong.
                # Mixxx's `KeyNotation` preference is display-only, and `library.key` is
                # written with `KeyNotation::ID3v2` hardcoded, so that column is traditional
                # notation no matter what the owner sets — the remedy was unreachable, and an
                # owner who followed it would have found the warning unchanged. The adapter
                # now derives Camelot from the notation-independent `key_id` enum instead
                # (`providers.mixxx._camelot_key`), so what survives to here is the case this
                # check should always have described: a key the *provider* could not parse.
                out.append(Finding(f"library_container {snap.identity}", "library-key-notation",
                    f"{len(bad)} track(s) have a key that is not Camelot notation "
                    f"(e.g. {', '.join(sorted(set(bad))[:5])}), so `key` criteria degrade to UNKNOWN "
                    "for them; run `tinkertune fetch` first — a snapshot captured before the adapter "
                    "derived Camelot from the provider's own key enum still holds the provider's raw "
                    "notation. A value that survives a fetch is one the provider itself could not "
                    "parse, and must be corrected there; the provider's key-notation *display* "
                    "preference has no effect on it",
                    "warning"))
    immune = sum(1 for t in CONTENT_TYPES for r in ctx.records.get(t, []) if P.protecting_attribute(r) is not None)
    out.append(Finding("library", "owner-immunity", f"{immune} note(s) carry owner-zone immunity markers and can never be pruned", "info"))
    for ident in getattr(ctx, "missing_snapshots", []):
        out.append(Finding(f"container {ident}", "snapshot-missing", "no snapshot file; identity-drift was not evaluated for it (run `tinkertune fetch`)", "info"))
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
    if doc is None and status == "sourced":
        # R29: `missing → sourced` is no longer an owner-only-flagged hand edit, so the
        # invariant is its backstop; a song with no Links note has no candidate either.
        add(ref, "state-invariant", "status sourced but no link has status candidate (the song has no Links note)")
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
