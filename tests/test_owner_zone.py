from songspindle.core import values as V

EXPECTED = ("ownerTag", "statusNote", "exclude", "excludeReason", "recheckAfter", "ownerRating")


def test_every_content_type_has_the_full_owner_zone():
    for type_ in V.CONTENT_TYPES:
        owner = {d.name for d in V.SCHEMA[type_] if d.zone is V.Zone.OWNER}
        assert set(EXPECTED) <= owner, type_


def test_immunity_attributes_are_owner_zone_minus_what_the_tool_writes():
    for type_ in V.CONTENT_TYPES:
        assert set(V.immunity_attributes(type_)) == set(EXPECTED), type_
        assert "status" not in V.immunity_attributes(type_)
    assert V.TOOL_WRITTEN_OWNER_ATTRIBUTES == frozenset({"status"})


def test_is_set_treats_tool_defaults_as_unset():
    ex = V.attr_def("song", "exclude")
    assert V.is_set(ex, True) and not V.is_set(ex, False) and not V.is_set(ex, None)
    tag = V.attr_def("song", "ownerTag")
    assert V.is_set(tag, ["x"]) and not V.is_set(tag, []) and not V.is_set(tag, None)
    note = V.attr_def("album", "statusNote")
    assert V.is_set(note, "keep") and not V.is_set(note, "") and not V.is_set(note, "   ")
    rating = V.attr_def("artist", "ownerRating")
    assert V.is_set(rating, 0) and not V.is_set(rating, None)


def test_library_container_generation_attributes_are_system_zone():
    for name in ("segments", "depth", "members", "missing"):
        d = V.attr_def("library_container", name)
        assert d is not None and d.zone is V.Zone.SYSTEM, name
    assert V.attr_def("library_container", "segments").multi is True
    assert V.GENERATION_ATTRIBUTES == ("segments", "depth", "members", "missing")


def test_crate_rule_schema_matches_cycle_2():
    names = {d.name for d in V.SCHEMA["crate_rule"]}
    assert {"tagSeparator", "pathSeparator"} <= names and "separator" not in names
    assert V.attr_def("crate_rule", "namePattern").multi is True
    assert V.RELATIONS["crate_rule"] == {"generatedCrate": True}
    assert V.RELATIONS["library_container"] == {"pairedContainer": True, "generatedBy": False}
