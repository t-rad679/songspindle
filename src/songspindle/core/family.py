"""Rule families (Cycle 2 §5): bounded combination expansion over discovered system tags,
`matchMode` resolved by rewriting the criteria AST (the evaluator never hears of it), and
expansion-time name validation. Pure functions over `Record`s and strings."""
from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from typing import Iterable

from songspindle.core import criteria as C
from songspindle.core.records import Record

MAX_NAME_LENGTH = 48
EXPANSION_CEILING = 64
DEFAULT_TAG_SEPARATOR = "/"
DEFAULT_PATH_SEPARATOR = " - "
DEFAULT_MATCH_MODE = "union"
MATCH_MODES = ("union", "intersection")
FAMILIES = ("combinations",)
# `ruleMode` is the mode spelling of `family`: "family" means the one family in FAMILIES.
RULE_MODES = ("single", "family")
_WORDS = ("Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve")


@dataclass(frozen=True)
class RuleSpec:
    identity: str
    note_id: str | None
    title: str
    display_name: str
    enabled: bool
    has_identity: bool
    criteria: str | None
    family: str | None
    tag_prefix: str | None
    min_size: int
    max_size: int | None
    name_pattern: tuple[str, ...]
    tag_separator: str
    path_separator: str
    match_mode: str | None
    rule_mode: str | None
    family_mode: str | None
    unreadable: tuple[str, ...]


def _int(value) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def rule_spec(record: Record) -> RuleSpec:
    a = record.attributes

    def text(key: str) -> str | None:
        value = a.get(key)
        return value.strip() if isinstance(value, str) and value.strip() else None

    rule_id, crate_name, rule_name = text("ruleId"), text("crateName"), text("ruleName")
    # Identity is not the name (see `values.CONFIG_KEYS["crate_rule"]`). `ruleId`
    # identifies the RULE; `crateName`/`ruleName` are text a human reads. A family rule
    # generates many crates, so only `namePattern` can name those — which is exactly why
    # the rule needs an identity of its own, and why either attribute satisfies the
    # identity requirement. `crateName` is the more specific of the two names (it names a
    # crate, not a rule), so it wins as the display name when both are present.
    identity = rule_id or crate_name or record.title
    display_name = crate_name or rule_name or record.title
    # `ruleMode: family` is the mode spelling of `family: combinations`: there is exactly
    # one family (`FAMILIES`), so naming the mode and naming the family say the same
    # thing. An unrecognised `ruleMode` is deliberately NOT treated as simple — it still
    # reads as a family rule so `_schema_problems` reports `bad-rulemode`, rather than
    # quietly generating the one crate a misspelled mode would otherwise produce.
    rule_mode = text("ruleMode")
    family = text("family") or ("combinations" if rule_mode else None)
    # Final review M4: a bare-string `namePattern` is one segment, not one segment per
    # character — a single-valued multi-value attribute reads back as a plain string.
    raw = a.get("namePattern") or ()
    pattern = tuple(str(p) for p in ((raw,) if isinstance(raw, str) else raw)) or ((display_name, "{tags}") if family else (display_name,))
    enabled = False if "enabled" in record.unreadable else bool(a.get("enabled", False))
    return RuleSpec(identity=identity, note_id=record.note_id, title=record.title, display_name=display_name,
                    enabled=enabled, has_identity=bool(rule_id or crate_name),
                    criteria=(a.get("criteria") or None), family=family, tag_prefix=(a.get("tagPrefix") or None),
                    min_size=_int(a.get("minSize")) or 1, max_size=_int(a.get("maxSize")), name_pattern=pattern,
                    tag_separator=a.get("tagSeparator") if isinstance(a.get("tagSeparator"), str) and a.get("tagSeparator") else DEFAULT_TAG_SEPARATOR,
                    path_separator=a.get("pathSeparator") if isinstance(a.get("pathSeparator"), str) and a.get("pathSeparator") else DEFAULT_PATH_SEPARATOR,
                    match_mode=(text("matchMode") or text("familyMode")), rule_mode=rule_mode,
                    family_mode=text("familyMode"), unreadable=tuple(record.unreadable))


def rule_specs(records: Iterable[Record]) -> list[RuleSpec]:
    return sorted((rule_spec(r) for r in records), key=lambda s: s.identity)


def discover_tags(songs: Iterable[Record], prefix: str) -> tuple[str, ...]:
    found = {t for s in songs for t in (s.attributes.get("tag") or []) if isinstance(t, str) and t.startswith(prefix) and len(t) > len(prefix)}
    return tuple(sorted(found, key=str.casefold))


def tag_display(tag: str, prefix: str) -> str:
    rest = tag[len(prefix):] if tag.startswith(prefix) else tag
    return rest[:1].upper() + rest[1:]


def size_word(k: int) -> str:
    return _WORDS[k] if 0 <= k < len(_WORDS) else str(k)


def combinations(tags: tuple[str, ...], min_size: int, max_size: int) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for k in range(max(min_size, 1), max_size + 1):
        out.extend(itertools.combinations(tags, k))
    return out


_SEGMENT_TOKEN = re.compile(r"\{(tags|sizeWord|size)\}")


def render_segments(pattern: tuple[str, ...], tags: tuple[str, ...], prefix: str, tag_separator: str) -> tuple[str, ...]:
    """Substitute `{tags}`/`{sizeWord}`/`{size}` in ONE pass over each original template
    segment (Ruling R11), so a tag whose display text happens to contain a literal token
    (e.g. a system tag `color/{sizeWord}-thing`) is never re-scanned once substituted."""
    joined = tag_separator.join(tag_display(t, prefix) for t in tags)
    k = len(tags)
    values = {"tags": joined, "sizeWord": size_word(k), "size": str(k)}
    return tuple(_SEGMENT_TOKEN.sub(lambda m: values[m.group(1)], seg) for seg in pattern)


def flat_name(segments: tuple[str, ...], path_separator: str) -> str:
    return path_separator.join(segments)


def normalized_name(name: str) -> str:
    return " ".join(name.split()).casefold()


@dataclass(frozen=True)
class GeneratedCrate:
    rule: str
    segments: tuple[str, ...]
    name: str
    criteria: C.Node
    tags: tuple[str, ...]
    size: int


@dataclass(frozen=True)
class ExpansionProblem:
    code: str
    severity: str
    rule: str
    message: str
    choices: tuple[str, ...] = ()


@dataclass
class Expansion:
    crates: list[GeneratedCrate]
    problems: list[ExpansionProblem]
    discovered_tags: dict[str, tuple[str, ...]]

    def blocking(self) -> list[ExpansionProblem]:
        return [p for p in self.problems if p.severity == "finding"]


def _conj(nodes: list[C.Node]) -> C.Node:
    node = nodes[0]
    for n in nodes[1:]:
        node = C.AndNode(node, n)
    return node


def rewrite_match_mode(base: C.Node | None, combo: tuple[str, ...], all_tags: tuple[str, ...], mode: str) -> C.Node:
    """§5.4-§5.5: `Effective AST = (<base>) AND (<combination>)`; under `intersection` the
    combination also negates every discovered tag NOT in it - strictly the complement within
    the discovered set, so a track belongs only to its exact combination crate."""
    parts: list[C.Node] = [C.TagPredicate(t) for t in combo]
    if mode == "intersection":
        parts += [C.NotNode(C.TagPredicate(t)) for t in all_tags if t not in combo]
    return _conj(([base] if base is not None else []) + parts)


def _schema_problems(spec: RuleSpec, tags: tuple[str, ...]) -> tuple[list[ExpansionProblem], C.Node | None]:
    probs: list[ExpansionProblem] = []
    base: C.Node | None = None
    if not spec.has_identity:
        probs.append(ExpansionProblem("missing-identity", "finding", spec.identity,
                                      f"crate rule note {spec.title!r} ({spec.note_id}) has no ruleId and no crateName; a rule needs an identity "
                                      f"of its own, because namePattern — not the rule — names the crates a family rule generates",
                                      ("set ruleId on the rule note (a slug, e.g. world-bass-colors)",
                                       "or set crateName, the one-field shorthand for a simple rule that generates a single crate")))
    if spec.criteria:
        try:
            base = C.parse(spec.criteria)
        except C.CriteriaError as exc:
            probs.append(ExpansionProblem("criteria-syntax", "finding", spec.identity, f"rule {spec.identity!r}: criteria {spec.criteria!r}: {exc}",
                                          ("fix the criteria expression at the column named",)))
    if spec.rule_mode is not None and spec.rule_mode not in RULE_MODES:
        probs.append(ExpansionProblem("bad-rulemode", "finding", spec.identity,
                                      f"rule {spec.identity!r}: ruleMode {spec.rule_mode!r} is not one of {', '.join(RULE_MODES)}",
                                      (f"set ruleMode to one of {', '.join(RULE_MODES)}, or drop it and set family instead",)))
    if spec.match_mode is not None and spec.family_mode is not None and spec.match_mode != spec.family_mode:
        probs.append(ExpansionProblem("matchmode-conflict", "warning", spec.identity,
                                      f"rule {spec.identity!r}: matchMode {spec.match_mode!r} and familyMode {spec.family_mode!r} disagree; "
                                      f"matchMode is the cycle-2 spelling and wins, so familyMode is ignored",
                                      ("drop familyMode, keeping matchMode",)))
    if spec.family:
        if spec.family not in FAMILIES:
            probs.append(ExpansionProblem("bad-family", "finding", spec.identity, f"rule {spec.identity!r}: family {spec.family!r} is not one of {', '.join(FAMILIES)}"))
        if spec.max_size is None:
            probs.append(ExpansionProblem("missing-maxsize", "finding", spec.identity,
                                          f"rule {spec.identity!r}: family rule has no maxSize; maxSize is required (there is no implicit 'all discovered tags' default)",
                                          ("set maxSize on the rule note",)))
        elif spec.max_size < spec.min_size:
            probs.append(ExpansionProblem("size-order", "finding", spec.identity,
                                          f"rule {spec.identity!r}: maxSize {spec.max_size} is smaller than minSize {spec.min_size}"))
        if spec.match_mode is not None and spec.match_mode not in MATCH_MODES:
            probs.append(ExpansionProblem("bad-matchmode", "finding", spec.identity,
                                          f"rule {spec.identity!r}: matchMode {spec.match_mode!r} is not one of {', '.join(MATCH_MODES)}"))
        if not spec.tag_prefix:
            probs.append(ExpansionProblem("missing-tagprefix", "finding", spec.identity, f"rule {spec.identity!r}: family rule has no tagPrefix"))
        elif not tags:
            probs.append(ExpansionProblem("no-tags", "warning", spec.identity,
                                          f"rule {spec.identity!r}: tagPrefix {spec.tag_prefix!r} matches no system tag in the library; the family expands to nothing"))
    elif spec.match_mode is not None:
        probs.append(ExpansionProblem("matchmode-on-simple", "warning", spec.identity,
                                      f"rule {spec.identity!r}: matchMode {spec.match_mode!r} has no effect on a rule without a family"))
    if not spec.family and not spec.criteria:
        probs.append(ExpansionProblem("missing-criteria", "finding", spec.identity, f"rule {spec.identity!r}: a rule without a family needs criteria"))
    return probs, base


def expand_rule(spec: RuleSpec, tags: tuple[str, ...], allow_large_expansion: bool = False) -> tuple[list[GeneratedCrate], list[ExpansionProblem]]:
    probs, base = _schema_problems(spec, tags)
    if any(p.severity == "finding" for p in probs):
        return [], probs
    if not spec.family:
        # The one crate is named by `name_pattern` (which defaults to the display name),
        # NOT by `spec.identity`: under a `ruleId` rule the identity is a slug, and using
        # it here would name the real crate in the owner's library `world-bass-colors`.
        segs = spec.name_pattern
        return [GeneratedCrate(spec.identity, segs, flat_name(segs, spec.path_separator), base, (), 0)], probs
    if not tags:
        return [], probs
    assert spec.max_size is not None and spec.tag_prefix is not None
    combos = combinations(tags, spec.min_size, spec.max_size)
    if len(combos) > EXPANSION_CEILING and not allow_large_expansion:
        probs.append(ExpansionProblem("ceiling", "finding", spec.identity,
                                      f"rule {spec.identity!r}: tagPrefix {spec.tag_prefix!r} matched {len(tags)} tag(s) ({', '.join(tags)}); sizes "
                                      f"{spec.min_size}..{spec.max_size} expand to {len(combos)} crate(s), above the ceiling of {EXPANSION_CEILING}",
                                      ("correct the rule: narrow tagPrefix (an unintended tag usually matched) or lower maxSize",
                                       "pass --allow-large-expansion to generate them anyway")))
        return [], probs
    mode = spec.match_mode or DEFAULT_MATCH_MODE
    crates: list[GeneratedCrate] = []
    longest: GeneratedCrate | None = None
    for combo in combos:
        segs = render_segments(spec.name_pattern, combo, spec.tag_prefix, spec.tag_separator)
        name = flat_name(segs, spec.path_separator)
        crate = GeneratedCrate(spec.identity, segs, name, rewrite_match_mode(base, combo, tags, mode), combo, len(combo))
        if not name.strip() or any(not s.strip() for s in segs):
            probs.append(ExpansionProblem("empty-name", "finding", spec.identity,
                                          f"rule {spec.identity!r}: namePattern {list(spec.name_pattern)!r} renders an empty segment for tags {list(combo)!r}"))
            continue
        if longest is None or len(name) > len(longest.name):
            longest = crate
        crates.append(crate)
    if longest is not None and len(longest.name) > MAX_NAME_LENGTH:
        probs.append(ExpansionProblem("over-length", "finding", spec.identity,
                                      f"rule {spec.identity!r}: namePattern {json.dumps(list(spec.name_pattern))} renders {longest.name!r} at "
                                      f"{len(longest.name)} characters; the library provider allows at most {MAX_NAME_LENGTH} characters and SongSpindle never truncates",
                                      ("shorten the base name segment",
                                       'shorten the tier label, e.g. "{sizeWord}" instead of "{sizeWord} Color"',
                                       "use a shorter tagSeparator or pathSeparator")))
        return [], probs
    return crates, probs


def expand_rules(specs: list[RuleSpec], songs: Iterable[Record], allow_large_expansion: bool = False) -> Expansion:
    songs = list(songs)
    crates: list[GeneratedCrate] = []
    problems: list[ExpansionProblem] = []
    discovered: dict[str, tuple[str, ...]] = {}
    for spec in specs:
        tags = discover_tags(songs, spec.tag_prefix) if spec.family and spec.tag_prefix else ()
        if spec.family:
            discovered[spec.identity] = tags
        found, probs = expand_rule(spec, tags, allow_large_expansion)
        problems.extend(probs)
        if spec.enabled:
            crates.extend(found)
    seen: dict[str, GeneratedCrate] = {}
    for crate in crates:
        key = normalized_name(crate.name)
        first = seen.get(key)
        if first is None:
            seen[key] = crate
        elif first.rule == crate.rule:
            problems.append(ExpansionProblem("collision", "finding", crate.rule,
                                             f"rule {crate.rule!r} generates the crate name {crate.name!r} twice (combinations {list(first.tags)!r} and {list(crate.tags)!r})",
                                             ("change namePattern or tagSeparator so every combination renders a distinct name",)))
        else:
            problems.append(ExpansionProblem("collision", "finding", first.rule,
                                             f"rules {first.rule!r} and {crate.rule!r} both generate the crate name {crate.name!r} "
                                             f"(compared case-insensitively and whitespace-normalised; {first.name!r} vs {crate.name!r})",
                                             (f"combine the two rules' criteria with OR in a single rule named {first.name!r}",
                                              "rename one of the rules")))
    return Expansion(crates, problems, discovered)
