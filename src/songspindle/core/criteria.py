"""The Criteria DSL (Cycle 2 §4): a recursive-descent parser over a small token stream,
typed AST nodes, a canonical renderer, and the Camelot validator. Evaluation lives in the
same module (Task 10) so the AST never leaks a backend or provider name - it sees a song
`Record` and a `ContainerResolver`, nothing else."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator, Union

from songspindle.core.state_machine import STATES


class CriteriaError(ValueError):
    def __init__(self, message: str, column: int):
        self.message, self.column = message, column
        super().__init__(f"{message} (column {column})")


@dataclass(frozen=True)
class AndNode:
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class OrNode:
    left: "Node"
    right: "Node"


@dataclass(frozen=True)
class NotNode:
    operand: "Node"


@dataclass(frozen=True)
class TagPredicate:
    slug: str


@dataclass(frozen=True)
class InContainerPredicate:
    selector: str
    quoted: bool


@dataclass(frozen=True)
class StatusPredicate:
    value: str


@dataclass(frozen=True)
class ComparisonPredicate:
    field: str
    op: str
    value: float | str


@dataclass(frozen=True)
class UnsetPredicate:
    field: str


Node = Union[AndNode, OrNode, NotNode, TagPredicate, InContainerPredicate, StatusPredicate, ComparisonPredicate, UnsetPredicate]

COMPARISON_FIELDS = ("bpm", "key")
ORDERED_OPS = ("<", "<=", ">", ">=")
EQUALITY_OPS = ("=", "!=")
_PREDICATE_NAMES = ("tag", "in", "status", "bpm", "key")
_CAMELOT = re.compile(r"^(1[0-2]|[1-9])([AB])$")


def canonical_camelot(text: str | None) -> str | None:
    if not isinstance(text, str):
        return None
    m = _CAMELOT.match(text.strip().upper())
    return f"{m.group(1)}{m.group(2)}" if m else None


# -- tokens --
@dataclass(frozen=True)
class Token:
    kind: str            # LPAREN RPAREN AND OR NOT PRED CMP
    column: int
    text: str = ""
    name: str = ""       # PRED/CMP: predicate or field name (lower-cased)
    value: str = ""      # PRED: raw value; CMP: raw right-hand side
    quoted: bool = False
    op: str = ""         # CMP
    op_column: int = 0   # CMP: column of the operator
    value_column: int = 0  # PRED/CMP: column of the value portion


_TOKEN = re.compile(
    r"""(?P<ws>\s+)
      | (?P<lparen>\()
      | (?P<rparen>\))
      | (?P<pred>(?P<pname>[A-Za-z_]\w*):(?:"(?P<pq>[^"]*)"|(?P<pu>"[^"]*$)|(?P<praw>[^\s()"]*)))
      | (?P<cmp>(?P<cname>[A-Za-z_]\w*)[ \t]*(?P<cop>[<>=!]+)[ \t]*(?P<cval>[^\s()]*))
      | (?P<word>[A-Za-z_]\w*)
    """, re.VERBOSE,
)


def tokenize(text: str) -> list[Token]:
    out: list[Token] = []
    i = 0
    n = len(text)
    while i < n:
        m = _TOKEN.match(text, i)
        if not m or m.end() == i:
            raise CriteriaError(f"unexpected character {text[i]!r}", i + 1)
        col = i + 1
        if m.group("ws"):
            pass
        elif m.group("lparen"):
            out.append(Token("LPAREN", col, "("))
        elif m.group("rparen"):
            out.append(Token("RPAREN", col, ")"))
        elif m.group("pred") is not None:
            pname = m.group("pname")
            name = pname.lower()
            if m.group("pu") is not None:
                raise CriteriaError("unterminated quoted value", col + len(pname) + 1)
            quoted = m.group("pq") is not None
            if quoted:
                value = m.group("pq")
                value_col = col + len(pname) + 2
            else:
                value = m.group("praw")
                value_col = col + len(pname) + 1
            out.append(Token("PRED", col, m.group(0), name=name, value=value, quoted=quoted, value_column=value_col))
        elif m.group("cmp") is not None:
            name = m.group("cname").lower()
            op = m.group("cop")
            op_col = m.start("cop") + 1
            if op not in ORDERED_OPS and op not in EQUALITY_OPS:
                raise CriteriaError(f"unknown operator {op!r} (expected one of {', '.join(ORDERED_OPS + EQUALITY_OPS)})", op_col)
            value_col = m.start("cval") + 1
            out.append(Token("CMP", col, m.group(0), name=name, op=op, value=m.group("cval"),
                             op_column=op_col, value_column=value_col))
        elif m.group("word"):
            w = m.group("word").upper()
            if w in ("AND", "OR", "NOT"):
                out.append(Token(w, col, w))
            else:
                raise CriteriaError(f"unknown predicate {m.group('word')!r} (expected tag:, in:, status:, bpm or key)", col)
        i = m.end()
    return out


# -- parser --
class _Parser:
    def __init__(self, text: str):
        if not text.strip():
            raise CriteriaError("empty criteria", 1)
        self.text, self.tokens, self.i = text, tokenize(text), 0

    def _peek(self) -> Token | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def _end_column(self) -> int:
        return len(self.text) + 1

    def parse(self) -> Node:
        node = self._or()
        t = self._peek()
        if t is not None:
            raise CriteriaError(f"unexpected {t.text!r} after a complete expression", t.column)
        return node

    def _or(self) -> Node:
        node = self._and()
        while (t := self._peek()) and t.kind == "OR":
            self.i += 1
            node = OrNode(node, self._and())
        return node

    def _and(self) -> Node:
        node = self._not()
        while (t := self._peek()) and t.kind == "AND":
            self.i += 1
            node = AndNode(node, self._not())
        return node

    def _not(self) -> Node:
        t = self._peek()
        if t and t.kind == "NOT":
            self.i += 1
            return NotNode(self._not())
        return self._primary()

    def _primary(self) -> Node:
        t = self._peek()
        if t is None:
            raise CriteriaError("expected a predicate or '(' but the expression ended", self._end_column())
        if t.kind == "LPAREN":
            self.i += 1
            node = self._or()
            close = self._peek()
            if close is None or close.kind != "RPAREN":
                raise CriteriaError("expected ')' to close the parenthesis", close.column if close else self._end_column())
            self.i += 1
            return node
        if t.kind == "RPAREN":
            raise CriteriaError("unexpected ')' with no matching '('", t.column)
        if t.kind in ("AND", "OR"):
            raise CriteriaError(f"expected a predicate before {t.text}", t.column)
        if t.kind == "NOT":
            raise CriteriaError("expected a predicate after NOT", t.column)
        self.i += 1
        return self._predicate(t)

    def _predicate(self, t: Token) -> Node:
        if t.kind == "CMP":
            return self._comparison(t)
        if t.name not in _PREDICATE_NAMES:
            raise CriteriaError(f"unknown predicate {t.name!r} (expected tag:, in:, status:, bpm or key)", t.column)
        if t.name in COMPARISON_FIELDS:
            if t.value.lower() == "unset" and not t.quoted:
                return UnsetPredicate(t.name)
            raise CriteriaError(f"{t.name}: takes only 'unset'; use '{t.name} <op> <value>' for a comparison", t.value_column)
        if t.value == "":
            raise CriteriaError(f"{t.name}: has an empty value", t.column)
        if t.name == "in":
            return InContainerPredicate(t.value, t.quoted)
        if t.name == "tag":
            return TagPredicate(t.value)
        if t.value not in STATES:
            raise CriteriaError(f"status {t.value!r} is not one of {', '.join(STATES)}", t.value_column)
        return StatusPredicate(t.value)

    def _comparison(self, t: Token) -> Node:
        if t.name not in COMPARISON_FIELDS:
            raise CriteriaError(f"unknown predicate {t.name!r} (only bpm and key take comparison operators)", t.column)
        if t.value == "":
            raise CriteriaError(f"expected a value after {t.op!r}", t.value_column)
        if t.name == "bpm":
            try:
                return ComparisonPredicate("bpm", t.op, float(t.value))
            except ValueError:
                raise CriteriaError(f"bpm comparison needs a number, got {t.value!r}", t.value_column) from None
        if t.op in ORDERED_OPS:
            raise CriteriaError(f"key supports only '=' and '!=' (Camelot is a wheel, not a scale); got {t.op!r}", t.op_column)
        key = canonical_camelot(t.value)
        if key is None:
            raise CriteriaError(f"key literal {t.value!r} is not Camelot notation (1A-12A, 1B-12B)", t.value_column)
        return ComparisonPredicate("key", t.op, key)


def parse(text: str) -> Node:
    return _Parser(text).parse()


# -- renderer and walkers --
def _fmt_num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(v)


def render(node: Node) -> str:
    if isinstance(node, OrNode):
        return f"{_sub(node.left, 1)} OR {_sub(node.right, 1)}"
    if isinstance(node, AndNode):
        return f"{_sub(node.left, 2)} AND {_sub(node.right, 2)}"
    if isinstance(node, NotNode):
        return f"NOT {_sub(node.operand, 3)}"
    if isinstance(node, TagPredicate):
        return f"tag:{node.slug}"
    if isinstance(node, InContainerPredicate):
        return f'in:"{node.selector}"' if node.quoted else f"in:{node.selector}"
    if isinstance(node, StatusPredicate):
        return f"status:{node.value}"
    if isinstance(node, ComparisonPredicate):
        return f"{node.field} {node.op} {_fmt_num(node.value) if node.field == 'bpm' else node.value}"
    return f"{node.field}:unset"


def _level(node: Node) -> int:
    return 1 if isinstance(node, OrNode) else 2 if isinstance(node, AndNode) else 3 if isinstance(node, NotNode) else 4


def _sub(node: Node, parent_level: int) -> str:
    text = render(node)
    return f"({text})" if _level(node) < parent_level or (parent_level == 3 and _level(node) < 4) else text


def walk(node: Node) -> Iterator[Node]:
    yield node
    if isinstance(node, (AndNode, OrNode)):
        yield from walk(node.left)
        yield from walk(node.right)
    elif isinstance(node, NotNode):
        yield from walk(node.operand)


def in_references(node: Node) -> list[InContainerPredicate]:
    return [n for n in walk(node) if isinstance(n, InContainerPredicate)]


# ── evaluation (§4.2 Kleene tri-state) ──
from typing import Iterable                                   # noqa: E402
from songspindle.core.containers import ContainerResolver      # noqa: E402
from songspindle.core.records import Record                    # noqa: E402

UNKNOWN = None


class CriteriaReferenceError(ValueError):
    def __init__(self, problems: list[tuple[InContainerPredicate, str]]):
        self.problems = problems
        super().__init__("; ".join(m for _, m in problems))


@dataclass(frozen=True)
class IndexContext:
    containers: ContainerResolver
    in_targets: dict[tuple[str, bool], frozenset[str]]

    @classmethod
    def build(cls, containers: ContainerResolver, nodes: Iterable[Node]) -> "IndexContext":
        """§10: 'a reference that does not resolve is an error, never an empty result'.
        Resolve every `in:` once, up front, so evaluation can never silently match nothing."""
        targets: dict[tuple[str, bool], frozenset[str]] = {}
        problems: list[tuple[InContainerPredicate, str]] = []
        seen: set[tuple[str, bool]] = set()
        for node in nodes:
            for ref in in_references(node):
                key = (ref.selector, ref.quoted)
                if key in targets or key in seen:
                    continue
                seen.add(key)
                hits = containers.resolve(ref.selector, ref.quoted)
                shown = render(ref)
                if not hits:
                    problems.append((ref, f"{shown} resolves to nothing"))
                    continue
                gen = [h for h in hits if h.generated]
                if gen:
                    problems.append((ref, f"{shown} names the generated container {gen[0].key} ({' / '.join(gen[0].segments)}), "
                                          f"generated by rule {gen[0].generated_by!r}; "
                                          f"criteria may only reference discovered crates or source containers — use a Tag Mapping on the "
                                          f"pairing's source container instead"))
                    continue
                if len(hits) > 1:
                    problems.append((ref, f"{shown} is ambiguous: " + ", ".join(f"{h.noun} {h.key}" for h in hits) +
                                          "; prefix the noun (crate/, playlist/, library/) or quote the full path"))
                    continue
                # R29: `in:` targets every identity that denotes the container, not just
                # the surviving notation, so a membership written under a superseded
                # notation still matches. `in_targets` was already set-valued and
                # evaluation is already `wanted & mine`, so this needs no new machinery.
                targets[key] = frozenset(i for h in hits for i in h.identities)
        if problems:
            raise CriteriaReferenceError(problems)
        return cls(containers, targets)


def _and(a: bool | None, b: bool | None) -> bool | None:
    if a is False or b is False:
        return False
    if a is None or b is None:
        return UNKNOWN
    return True


def _or(a: bool | None, b: bool | None) -> bool | None:
    if a is True or b is True:
        return True
    if a is None or b is None:
        return UNKNOWN
    return False


def _absent(value) -> bool:
    return value is None or value == ""


def evaluate_tri(node: Node, song: Record, context: IndexContext) -> bool | None:
    a = song.attributes
    if isinstance(node, AndNode):
        return _and(evaluate_tri(node.left, song, context), evaluate_tri(node.right, song, context))
    if isinstance(node, OrNode):
        return _or(evaluate_tri(node.left, song, context), evaluate_tri(node.right, song, context))
    if isinstance(node, NotNode):
        v = evaluate_tri(node.operand, song, context)
        return UNKNOWN if v is None else (not v)
    if isinstance(node, TagPredicate):
        return node.slug in set(a.get("tag") or []) | set(a.get("ownerTag") or [])
    if isinstance(node, InContainerPredicate):
        wanted = context.in_targets.get((node.selector, node.quoted), frozenset())
        mine = {r.identity for r in song.memberships.playable_in} | {r.identity for r in song.memberships.wanted_in}
        return bool(wanted & mine)
    if isinstance(node, StatusPredicate):
        return a.get("status") == node.value
    if isinstance(node, UnsetPredicate):
        return _absent(a.get(node.field))
    value = a.get(node.field)
    if node.field == "bpm":
        if _absent(value) or isinstance(value, bool) or not isinstance(value, (int, float)):
            return UNKNOWN
        return {"=": value == node.value, "!=": value != node.value, "<": value < node.value, "<=": value <= node.value,
                ">": value > node.value, ">=": value >= node.value}[node.op]
    key = canonical_camelot(value if isinstance(value, str) else None)
    if key is None:
        return UNKNOWN
    return key == node.value if node.op == "=" else key != node.value


def evaluate_criteria(node: Node, song: Record, context: IndexContext) -> bool:
    """§4.2 item 3: UNKNOWN collapses to False at the boundary."""
    return evaluate_tri(node, song, context) is True


def count_unknown(node: Node, songs: Iterable[Record], context: IndexContext) -> int:
    return sum(1 for s in songs if evaluate_tri(node, s, context) is UNKNOWN)
