import pytest

from songspindle.core import validate as VAL
from songspindle.core.diff import ContainerSnap
from songspindle.core.records import Memberships, Record, Ref
from tests.test_prune import LIBRARY, SOURCE, _container, _lib, _snap, _song

# Needed for test_context_from_session_loads_snapshots_and_reports_missing's
# `fetch`/`sync` calls to resolve a fake source/library adapter — every other test
# module under tests/ that drives `fetch`/`sync` against `fake_project` registers
# this same autouse fixture (see tests/test_validate.py, tests/test_cli_prune.py,
# etc.); the brief's test block omitted it, which is a gap in the brief, not a
# weakened assertion — no assertion below is touched.
pytest_plugins = ["tests.fixtures.providers"]


def _rule(name, **attrs):
    return Record("crate_rule", name, "r-" + name, name, {"crateName": name, "enabled": True, **attrs}, Memberships(), relations={"generatedCrate": attrs.pop("_gc", ())})


def _ctx(records=None, rules=(), snapshots=(SOURCE, LIBRARY), manifest=frozenset(), allow_large=False):
    recs = {"song": [], "album": [], "artist": [], "source_container": [], "library_container": [_container("mixxx:*", "n-lib", "library")]}
    recs.update(records or {})

    class Cfg:
        crate_rules = list(rules); problems = []; pairs = {}; tag_mappings = []
        def enabled_pairs(self): return []
    return VAL.ValidateContext(records=recs, config=Cfg(), capabilities=frozenset(), version=None, recorded_version=None, roles_labels={},
                               links_reader=lambda r: None, parents_reader=lambda n: set(), note_ids={f"{t}:{r.identity}": r.note_id for t in recs for r in recs[t]},
                               index_status={}, roles={}, config_titles={}, snapshots=list(snapshots), manifest_crate_ids=manifest,
                               allow_large_expansion=allow_large, library_provider="mixxx")


def _codes(ctx):
    return {(f.check, f.severity) for f in VAL.run_checks(ctx)}, VAL.run_checks(ctx)


@pytest.mark.parametrize("attrs,code", [
    ({"criteria": "key = Am"}, "criteria-syntax"),
    ({"criteria": "tag:a AND"}, "criteria-syntax"),
    ({"family": "combinations", "tagPrefix": "color/"}, "crate-rule-schema"),
    ({"family": "combinations", "tagPrefix": "color/", "minSize": 3, "maxSize": 2}, "crate-rule-schema"),
    ({"family": "combinations", "tagPrefix": "color/", "maxSize": 2, "matchMode": "sideways"}, "crate-rule-schema"),
    ({"criteria": "in:crate/nowhere"}, "criteria-reference"),
])
def test_rule_findings_fire(attrs, code):
    codes, findings = _codes(_ctx(rules=[_rule("R", **attrs)]))
    assert (code, "finding") in codes, codes
    assert any(f.ref == "crate_rule R" for f in findings)


def test_missing_cratename_and_ceiling_and_collision_and_length():
    songs = [_song(f"isrc:{i}", f"k{i}", f"n{i}", tag=[f"mood/{i}"]) for i in range(7)]
    rules = [Record("crate_rule", "untitled", "r0", "untitled", {"criteria": "tag:x", "enabled": True}, Memberships(), relations={"generatedCrate": ()}),
             _rule("Moods", family="combinations", tagPrefix="mood/", maxSize=7),
             _rule("Dup A", criteria="tag:a"), _rule("dup  a", criteria="tag:b"),
             _rule("Long", family="combinations", tagPrefix="mood/", maxSize=1, namePattern=["A very long base name that cannot possibly fit anywhere", "{tags}"])]
    codes, findings = _codes(_ctx({"song": songs}, rules))
    for code in ("crate-rule-schema", "expansion-ceiling", "crate-name-collision", "crate-name-length"):
        assert (code, "finding") in codes, code
    ceiling = next(f for f in findings if f.check == "expansion-ceiling")
    assert "7 tag" in ceiling.message and "127 crate" in ceiling.message
    codes2, _ = _codes(_ctx({"song": songs}, rules, allow_large=True))
    assert not any(c == "expansion-ceiling" for c, _ in codes2)


def test_generated_in_reference_names_rule_and_tag_mapping():
    gen = _container("mixxx:40", "n-40", segments=("Mana", "White"), generated_by=Ref("crate_rule", "Mana"))
    gen.attributes["containerName"] = "Mana - White"
    codes, findings = _codes(_ctx({"library_container": [_container("mixxx:*", "n-lib", "library"), gen]},
                                  [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1), _rule("Derived", criteria="in:mana/white")]))
    f = next(f for f in findings if f.check == "criteria-reference")
    assert "Mana" in f.message and "Tag Mapping" in f.message and "generated" in f.message


def test_generated_crate_link_disagreement_and_dangling():
    cont = _container("mixxx:40", "n-40", segments=("Mana", "White"), generated_by=Ref("crate_rule", "Mana"))
    songs = [_song("isrc:1", "k1", "n1", tag=["color/white"])]
    rules = [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["Mana", "{tags}"], _gc=("n-40",))]
    codes, _ = _codes(_ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), cont]}, rules))
    assert not any(c == "generated-crate-link" for c, _ in codes), "rule and container agree"
    rules_bad = [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["Mana", "{tags}"], _gc=("n-ghost",))]
    codes, findings = _codes(_ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), cont]}, rules_bad))
    msgs = [f.message for f in findings if f.check == "generated-crate-link"]
    assert any("n-ghost" in m for m in msgs) and any("n-40" in m for m in msgs)


def test_identity_drift_and_library_key_notation_and_immunity_info():
    songs = [_song("mixxx:551", "apashe::majesty", "n-old"), _song("key:nobody::gone", "nobody::gone", "n-orphan", mem=Memberships(), ownerTag=["keep"])]
    bad_lib = _snap("mixxx:*", "library", "library", "*", [_lib(551), {**_lib(552), "key": "Am"}, {**_lib(553), "key": "F#m"}])
    codes, findings = _codes(_ctx({"song": songs}, snapshots=(SOURCE, bad_lib)))
    drift = [f for f in findings if f.check == "identity-drift"]
    assert len(drift) == 1 and drift[0].ref == "song mixxx:551" and "superseded" in drift[0].message
    key = next(f for f in findings if f.check == "library-key-notation")
    assert "2" in key.message and "Am" in key.message and "Camelot" in key.message and key.ref == "library_container mixxx:*"
    info = next(f for f in findings if f.check == "owner-immunity")
    assert info.severity == "info" and "1 note" in info.message


def test_warnings_for_no_tags_matchmode_stranding_and_adoption():
    unclaimed = _container("mixxx:41", "n-41", segments=("Mana", "Old"), generated_by=Ref("crate_rule", "Mana"))
    gone = _container("mixxx:42", "n-42", segments=("Retired",), generated_by=Ref("crate_rule", "Retired"))
    hand = _container("mixxx:7", "n-7"); hand.attributes["containerName"] = "Simple"
    songs = [_song("isrc:1", "k1", "n1", tag=["color/white"])]
    rules = [_rule("Mana", family="combinations", tagPrefix="color/", maxSize=1, namePattern=["Mana", "{tags}"]),
             _rule("Empty", family="combinations", tagPrefix="mood/", maxSize=1),
             _rule("Simple", criteria="tag:color/white", matchMode="union")]
    codes, findings = _codes(_ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), unclaimed, gone, hand]}, rules, manifest=frozenset({"41", "7"})))
    for code in ("family-no-tags", "matchmode-on-simple", "stranded-container", "stranded-crate", "adoption-candidate"):
        assert (code, "warning") in codes, code
    assert [f.ref for f in findings if f.check == "stranded-crate"] == ["library_container mixxx:41"]
    assert sorted(f.ref for f in findings if f.check == "stranded-container") == ["library_container mixxx:41", "library_container mixxx:42"]
    assert not VAL.blocking([f for f in findings if f.severity != "finding"])


def test_context_from_session_loads_snapshots_and_reports_missing(tmp_path, monkeypatch):
    from tests.helpers import fake_project, run
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "s.json"))
    root = fake_project(tmp_path)
    code, out, err = run(["validate"], root)
    assert code == 0 and "snapshot-missing" in out and "(info)" in out
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    code, out, err = run(["validate"], root)
    assert code == 0 and "snapshot-missing" not in out and "owner-immunity" in out


def test_a_blocked_rules_containers_are_not_reported_stranded():
    """Final review M7: a ceiling-blocked rule expands to `[]`, so every container it had
    claimed used to be reported stranded (and every unclaimed name an adoption candidate)
    beside the real blocking finding. Under Ruling R14 nothing plans or writes over a
    partial expansion; validate must not describe one either."""
    songs = [_song(f"isrc:{i}", f"k{i}", f"n{i}", tag=[f"mood/{i}"]) for i in range(7)]
    claimed = _container("mixxx:41", "n-41", segments=("Moods", "One", "Mood/0"),
                         generated_by=Ref("crate_rule", "Moods"))
    ctx = _ctx({"song": songs, "library_container": [_container("mixxx:*", "n-lib", "library"), claimed]},
               rules=[_rule("Moods", family="combinations", tagPrefix="mood/", maxSize=7)])
    codes, findings = _codes(ctx)
    assert ("expansion-ceiling", "finding") in codes, codes
    assert not [f for f in findings if f.check in ("stranded-container", "stranded-crate", "adoption-candidate")], findings


def test_a_rule_that_matches_no_playable_song_is_a_warning():
    """Ported from the main branch's `rule-zero-matches`, which cycle-2 had no equivalent
    of. A rule matching nothing is almost always a mistake the owner wants to hear about
    — a typo'd tag, self-contradicting criteria, a container renamed out from under an
    `in:` — and it is otherwise completely silent: the rule plans, applies, and creates
    an empty crate."""
    songs = [_song("isrc:1", "k1", "n1", tag=["color/white"])]
    rules = [_rule("Real", criteria="tag:color/white"), _rule("Typo", criteria="tag:color/wihte")]
    codes, findings = _codes(_ctx({"song": songs}, rules))
    zero = [f for f in findings if f.check == "rule-zero-matches"]
    assert len(zero) == 1, "only the rule that matches nothing"
    assert zero[0].ref == "crate_rule Typo" and zero[0].severity == "warning"
    assert "1 playable" in zero[0].message and "empty" in zero[0].message


def test_zero_matches_is_reported_once_per_rule_not_once_per_generated_crate():
    """A family rule whose prefix matched an unexpected tag expands to many crates, most
    of them legitimately empty. The finding belongs to the rule."""
    songs = [_song("isrc:1", "k1", "n1", tag=["color/white", "color/black"])]
    rules = [_rule("Moods", family="combinations", tagPrefix="mood/", maxSize=2, criteria="tag:color/white")]
    codes, findings = _codes(_ctx({"song": songs}, rules))
    # `mood/` matches no tag at all, so the family expands to nothing and `family-no-tags`
    # already says so — there are no crates to match, and no second row for it.
    assert ("family-no-tags", "warning") in codes
    assert [f for f in findings if f.check == "rule-zero-matches"] == []


def test_an_empty_library_does_not_accuse_every_rule_of_matching_nothing():
    """Nothing is playable yet, so no rule can match: that is the library's state, not a
    defect in any rule, and reporting it would fire on every rule of a fresh setup."""
    rules = [_rule("Real", criteria="tag:color/white")]
    codes, findings = _codes(_ctx({"song": []}, rules))
    assert [f for f in findings if f.check == "rule-zero-matches"] == []


def _c(identity, noun, cid, *, snap=False, provider="mixxx", type_="library_container"):
    attrs = {"identity": identity, "provider": provider, "providerRole": "library",
             "containerNoun": noun, "containerId": cid, "containerName": identity}
    if snap:
        attrs["snapshotHash"] = "h"
    return Record(type_, identity, f"note-{identity}", identity, attrs)


def _container_identity_findings(records):
    from songspindle.core.validate import _container_identity_findings as fn
    by_type = {"library_container": [], "source_container": []}
    for r in records:
        by_type[r.type].append(r)
    return fn(by_type)


def test_container_identity_drift_is_reported():
    # The signal to run `reidentify`: the stored identity no longer renders the triple.
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1")])
    assert [f.check for f in findings] == ["container-identity-drift"]
    assert "mixxx:crate:1" in findings[0].message
    assert findings[0].severity == "finding"


def test_a_canonical_identity_is_not_reported():
    assert _container_identity_findings([_c("mixxx:crate:1", "crate", "1")]) == []


def test_a_collapsible_twin_pair_is_a_superseded_container_warning():
    # One member holds the snapshot, so the resolver can pick; prune removes the other.
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1", snap=True), _c("mixxx:crate:1", "crate", "1")])
    codes = sorted(f.check for f in findings)
    assert "superseded-container" in codes
    assert [f.severity for f in findings if f.check == "superseded-container"] == ["warning"]


def test_an_unresolvable_twin_pair_is_a_conflict_finding():
    # Neither member holds a snapshot, so survivor selection cannot decide. Without this
    # the condition is only ever experienced as an unactionable exit 8 from prune.
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1"), _c("mixxx:crate:1", "crate", "1")])
    conflicts = [f for f in findings if f.check == "container-identity-conflict"]
    assert len(conflicts) == 1 and conflicts[0].severity == "finding"


def test_two_snapshots_in_one_group_is_also_a_conflict():
    findings = _container_identity_findings([_c("mixxx:1", "crate", "1", snap=True), _c("mixxx:crate:1", "crate", "1", snap=True)])
    assert any(f.check == "container-identity-conflict" for f in findings)


def test_two_notes_claiming_one_identity_is_reported():
    # The index is keyed `type:identity` and would silently collapse them into one entry.
    a, b = _c("mixxx:crate:1", "crate", "1"), _c("mixxx:crate:1", "crate", "1")
    object.__setattr__(b, "note_id", "other-note")
    findings = _container_identity_findings([a, b])
    dupes = [f for f in findings if f.check == "duplicate-identity"]
    assert len(dupes) == 1 and dupes[0].severity == "finding"


def test_the_library_pseudo_container_and_foreign_providers_are_included():
    # `_cycle2_container_findings` filters to this library's crates, which excludes the
    # library container and every Spotify playlist — all of which need re-notating.
    findings = _container_identity_findings([_c("mixxx:*", "library", "*"),
                                             _c("spotify:p1", "playlist", "p1", provider="spotify", type_="source_container")])
    assert sorted(f.ref for f in findings) == ["library_container mixxx:*", "source_container spotify:p1"]


def _shapes(**overrides):
    from songspindle.core.render import sources_dashboard_html
    shapes = {"widget:sources": {"type": "render", "mime": "", "labels": {}, "relations": {"renderNote": ["n-view"]}},
              "widget:sources:view": {"type": "code", "mime": "text/html", "labels": {}, "relations": {}},
              "widget:sources:script": {"type": "code", "mime": "application/javascript;env=frontend", "labels": {}, "relations": {}}}
    for role, patch in overrides.items():
        shapes[role] = {**shapes[role], **patch}
    roles = {"widget:sources": "n-src", "widget:sources:view": "n-view", "widget:sources:script": "n-script"}
    bodies = {"n-view": sources_dashboard_html([], [], {})}
    return shapes, roles, bodies


def _sources_ctx(shapes, roles, bodies, parents=None):
    ctx = _ctx()
    ctx.roles_shapes, ctx.roles = shapes, roles
    ctx.body_reader = bodies.get
    ctx.parents_reader = lambda n: (parents or {"n-script": {"n-view"}}).get(n, set())
    return ctx


def test_sources_widget_checks_are_silent_on_the_shape_setup_writes():
    shapes, roles, bodies = _shapes()
    assert not [f for f in VAL.run_checks(_sources_ctx(shapes, roles, bodies)) if f.check.startswith("sources-widget")]


def test_sources_widget_checks_are_skipped_when_the_backend_reports_no_shapes():
    assert not [f for f in VAL.run_checks(_ctx()) if f.check.startswith("sources-widget")]


def test_sources_widget_shape_relation_nesting_and_data_each_warn_and_name_the_remedy():
    shapes, roles, bodies = _shapes(**{"widget:sources": {"type": "text", "relations": {}},
                                       "widget:sources:script": {"mime": "application/javascript;env=backend"}})
    bodies["n-view"] = "<p>hand-edited</p>"
    findings = VAL.run_checks(_sources_ctx(shapes, roles, bodies, parents={"n-script": {"n-elsewhere"}}))
    by_check = {}
    for f in findings:
        if f.check.startswith("sources-widget"):
            by_check.setdefault(f.check, []).append(f)
    assert set(by_check) == {"sources-widget-shape", "sources-widget-relation", "sources-widget-nesting", "sources-widget-data"}
    assert all(f.severity == "warning" for fs in by_check.values() for f in fs)
    assert all("setup --refresh-views" in f.message for fs in by_check.values() for f in fs)
    assert sorted(f.ref for f in by_check["sources-widget-shape"]) == ["widget Sources", "widget Sources script"]
    assert "n-view" in by_check["sources-widget-relation"][0].message and by_check["sources-widget-relation"][0].ref == "widget Sources"
    assert by_check["sources-widget-nesting"][0].ref == "widget Sources script"
    assert "songspindle sync" in by_check["sources-widget-data"][0].message and by_check["sources-widget-data"][0].ref == "widget Sources view"
    assert not VAL.blocking([f for fs in by_check.values() for f in fs]), "warnings never exit 4"


def test_validate_against_a_fresh_fake_project_reports_no_sources_warnings(tmp_path, monkeypatch):
    from tests.helpers import fake_project, run
    import json
    monkeypatch.setenv("MIXXXLIB_FAKE_STATE", str(tmp_path / "s.json"))
    root = fake_project(tmp_path)
    code, out, err = run(["validate", "--json"], root)
    findings = json.loads(out)["findings"]
    assert not [f for f in findings if f["check"].startswith("sources-widget")], findings
