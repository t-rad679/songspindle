"""Per-library research preferences (R33).

The research skill's taste (where to search, how many sources, what to prefer) lives in the
skill's `## Default preferences` section. A library overrides it from an owner-written note
titled `RESEARCH.md`, a direct child of the library root. The note is read by the
controller's judgement, never parsed into fields here; this module only finds it, refuses
an ambiguous library, and renders the one-time `--init` template.

`RESEARCH_SECTIONS` is the spec's table as data: `--init` renders it, and
`tests/test_skills.py` checks the skill's headings and its PREFERENCES block against it. The
one-line defaults are a summary for the template; the skill's text is authoritative.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from songspindle.errors import RefusedError

RESEARCH_TITLE = "RESEARCH.md"


@dataclass(frozen=True)
class Section:
    heading: str
    subagents: bool          # True: the controller restates it into the dispatch prompt's PREFERENCES block
    default: str             # one line, for the --init template's comment


RESEARCH_SECTIONS: tuple[Section, ...] = (
    Section("Wave", False, "subagents on the controller's own model, named explicitly; wave size 5; one track per agent"),
    Section("Sources per track", True, "up to 3, a ceiling and not a quota; zero is an acceptable answer"),
    Section("Store spread", True, "three different stores beat three pages on one store"),
    Section("Where to search", True, "Bandcamp search API, then artist/label Bandcamp /music, then Beatport/Juno/Bleep, "
                                     "then a label store, then Hypeddit/Toneten, then SoundCloud free DL"),
    Section("Source ranking", True, "Bandcamp free/NYP, artist free-download gate, label compilation, Bandcamp paid, "
                                    "label store, Beatport/Juno, SoundCloud free DL"),
    Section("Page access", True, "the store's API, then a raw page fetch, then a browser used read-only"),
    Section("Free gates", True, "Hypeddit, Toneten and SoundCloud free downloads are acceptable sources"),
    Section("Bundles vs singles", True, "prefer a release at comparable cost; a 12-track $13 album that clears one "
                                        "queued track loses to the $1 single"),
    Section("Format preference", True, "lossless first; FLAC is fine because import converts it to AIFF"),
    Section("Queue", False, "bundles first (status --bundles); all tiers, --tier A only on request"),
    Section("After the wave", False, "run sync yourself"),
    Section("Direct files", False, "ask before downloading; a standing yes for free files may be written here"),
    Section("Report", False, "per track: found, recommended link, price, formats, doubt; name the wave size and model"),
    Section("Tone", False, "do not urge purchases; say high-signal, never most played"),
    Section("Spending", True, "record the price in the currency the page shows; no price cap; no excluded stores"),
)

_INTRO = (
    "<!-- Research preferences for this library, read by the research skill at the start of every run. -->",
    "<!-- Write under a heading to replace or amend that default. A heading with nothing under it but its comment keeps the default. -->",
    "<!-- A heading you add is read as extra guidance. Hard rules, verification and the trust/quality scales are not preferences. -->",
    "<!-- SongSpindle created this note once (prefs research --init) and will never write it again. -->",
)


def research_template() -> str:
    """The body `prefs research --init` writes: the headings, each default as a comment
    only. Defaults are never copied in as values, so later improvements to the skill's
    defaults still reach this library."""
    lines = [f"# {RESEARCH_TITLE}", "", *_INTRO, ""]
    for s in RESEARCH_SECTIONS:
        lines += [f"## {s.heading}", "", f"<!-- default: {s.default} -->", ""]
    return "\n".join(lines)


def research_doc(backend: Any) -> dict[str, Any]:
    """`{found, note_id, title, format, body}` for the library's RESEARCH.md. Zero notes is
    `found: False` (defaults apply). Two or more is refused, naming every id: the tool never
    guesses which one the owner meant."""
    notes = backend.library_notes_titled(RESEARCH_TITLE)
    if len(notes) > 1:
        ids = [n.note_id for n in notes]
        raise RefusedError(f"{len(ids)} notes titled {RESEARCH_TITLE} under the library root ({', '.join(ids)}); "
                           "keep one and rename or move the others", choices=ids)
    if not notes:
        return {"found": False, "note_id": None, "title": None, "format": None, "body": None}
    n = notes[0]
    return {"found": True, "note_id": n.note_id, "title": n.title, "format": n.format, "body": backend.read_body(n.note_id) or ""}
