"""Out-of-band fix `ck97BP0D2SUq`: template definitions are files in the repository that
`setup` copies into the library, so every installation gets the same templates and no
agent has to know how to build one. `core/values.SCHEMA` stays the authority; these
tests pin the files to it so the two can never drift."""
import json

from songspindle.backends.trilium import schema as S
from songspindle.backends.trilium import templates as T
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.interface import LibrarySpec
from songspindle.core import values as V
from tests.fake_etapi import FakeEtapi


def test_every_type_has_a_template_file_matching_schema():
    assert set(T.TITLES) == set(V.CONTENT_TYPES) | set(V.CONFIG_TYPES)
    for type_ in T.TITLES:
        on_disk = T.load(type_)
        assert on_disk == T.generate(type_), f"{type_}.json has drifted from SCHEMA; run `python -m songspindle.backends.trilium.templates --write`"
        assert on_disk.title == S.TEMPLATE_TITLES[type_]
        assert on_disk.attributes[:2] == (("label", "template", ""), ("label", V.TYPE_LABEL, type_))


def test_dump_round_trips_and_is_stable():
    for type_ in T.TITLES:
        t = T.generate(type_)
        text = T.dump(t)
        assert json.loads(text)["type"] == type_
        assert T.dump(t) == text
        assert T.path(type_).read_text(encoding="utf-8") == text


def test_setup_creates_templates_from_the_files():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    for type_, title in T.TITLES.items():
        note = etapi.get_note(lib.roles[f"template:{type_}"])
        assert note["title"] == title and note["type"] == T.load(type_).note_type
        owned = {(a["type"], a["name"], a["value"]) for a in note["attributes"] if a["noteId"] == note["noteId"]}
        assert owned == set(T.load(type_).attributes)


def test_refresh_reapplies_every_file_attribute_to_every_template():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    pair = etapi.get_note(lib.roles["template:pair"])
    for a in [a for a in pair["attributes"] if a["name"] == "label:enabled"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == ["template:pair"]
    names = {a["name"]: a["value"] for a in etapi.get_note(lib.roles["template:pair"])["attributes"]}
    assert names["label:enabled"] == "promoted,single,boolean"
    assert b.refresh_views() == []
