"""The ten template definitions as files (§5.2, out-of-band fix `ck97BP0D2SUq`): one JSON
file per §6 type, copied into `SONGSPINDLE/Templates` by `setup` and re-applied by `setup
--refresh-views`. `core/values.SCHEMA` is the authority; `generate()` derives a file from
it and `tests/test_templates.py` fails if a file on disk differs. Regenerate with
`python -m songspindle.backends.trilium.templates --write`."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

from songspindle.core import values as V

TITLES = {"song": "Song", "album": "Album", "artist": "Artist", "source_container": "Source Container",
          "library_container": "Library Container", "provider": "Provider", "pair": "Pair",
          "tag_mapping": "Tag Mapping", "crate_rule": "Crate Rule", "binding": "Binding"}
_DEF_TYPE = {V.AttrType.TEXT: "text", V.AttrType.NUMBER: "number", V.AttrType.DATE: "date",
             V.AttrType.DATETIME: "datetime", V.AttrType.BOOLEAN: "boolean"}
_TABLE_TYPES = ("album", "artist", "source_container", "library_container")
_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Template:
    type: str
    title: str
    note_type: str
    content: str
    attributes: tuple[tuple[str, str, str], ...]     # (attribute type, name, value), in write order


def definition(d: V.AttrDef) -> str:
    return f"promoted,{'multi' if d.multi else 'single'},{_DEF_TYPE[d.type]}"


def generate(type_: str) -> Template:
    attrs: list[tuple[str, str, str]] = [("label", "template", ""), ("label", V.TYPE_LABEL, type_)]
    for d in V.SCHEMA[type_]:
        attrs.append(("label", f"label:{d.name}", definition(d)))
    for rel, multi in V.RELATIONS[type_].items():
        attrs.append(("label", f"relation:{rel}", f"promoted,{'multi' if multi else 'single'}"))
    if type_ in _TABLE_TYPES:
        attrs.append(("label", "viewType", "table"))
    return Template(type_, TITLES[type_], "text", "", tuple(attrs))


def path(type_: str) -> Path:
    return _DIR / f"{type_}.json"


def load(type_: str) -> Template:
    d = json.loads(path(type_).read_text(encoding="utf-8"))
    return Template(d["type"], d["title"], d["note_type"], d["content"], tuple(tuple(a) for a in d["attributes"]))


def dump(t: Template) -> str:
    doc = {"type": t.type, "title": t.title, "note_type": t.note_type, "content": t.content,
           "attributes": [list(a) for a in t.attributes]}
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["--write"]:
        print("usage: python -m songspindle.backends.trilium.templates --write", file=sys.stderr)
        return 2
    for type_ in TITLES:
        path(type_).write_text(dump(generate(type_)), encoding="utf-8")
        print(f"wrote {path(type_).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
