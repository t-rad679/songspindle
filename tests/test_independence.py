"""§2.4, §2.5, §14: no provider name and no backend name anywhere in the package that
is not a legitimate, by-design place to say one — not just in `core/`.

**Why widened beyond `core/`.** A core/-only gate missed a provider name that was once
baked straight into `backends/interface.py` (`LibrarySpec.adapters = ("spotify", "mixxx")`
— since removed, Ruling 29) — the Storage Backend Interface, which IS the neutrality
boundary `core/` is built on top of. A leak there is just as real as a leak in `core/`
itself: nothing downstream can tell a provider-neutral `core/` from a provider-neutral
`core/` sitting on a Storage Backend Interface that silently assumes Spotify and Mixxx.
So this gate now scans the whole `src/songspindle` package, carving out only the
directories/files where a backend or provider name is legitimate by design, and two
single, explicitly-named identifiers that are sanctioned exceptions.

**What stays `core/`-only, deliberately, and why.**
- The "no `songspindle.backends` import" check and the "capabilities only in
  `features.py`/`validate.py`" check are themselves specifically about `core/`'s own
  purity (§2.5 names `core/features.py` and `core/validate.py`, not the package as a
  whole) — a backend necessarily imports and branches on `Capability` to build
  `Library.capabilities`, declare `FEATURES`, etc. Widening *these* checks would fail
  on code that is required to exist exactly where it does.
- `BACKEND_REPR_WORDS` (`branch`, `clone`) — the Trilium note-tree vocabulary `core/`
  must talk about only through `Memberships`, never directly — stays `core/`-only for
  the same reason: `backends/fake.py` and `backends/trilium/backend.py` (and
  `backends/interface.py`'s own docstrings) legitimately use "branch"/"clone" throughout
  because implementing branches and clones *is* a storage backend's job. Confirmed by
  running the widened regex against `backends/fake.py`: real, non-comment occurrences
  (`"branch order = creation order"` as a field comment, `"branch+"/"branch-"` as actual
  returned change-codes) are exactly the kind of code this gate must not break.
  Within `core/` itself, `validate.py` legitimately needs this vocabulary too: the spec
  names `validate` as the sole place the branch-versus-relation check lives (§4.4's
  capability table: `tree.clones` → `multi_parent` → `validate`; §9.5/§14: "a clone
  branch without its relation or a relation without its branch"), gated by the same
  `tree.clones` capability that routes through `core/features.py`'s `enabled()`. This is
  not a leak; it is the one core module the spec designates to compare backend-rendered
  clones against backend-neutral relations, exactly the same shape of exception §2.5
  already grants `features.py` and `validate.py` for `Capability` itself. **Fix round 2,
  Finding 3 revised how this is granted**: not a whole-file skip of `validate.py` (which
  Finding 1 showed is exactly the kind of blind spot that can hide an unrelated, real
  leak in a file that is actively growing), but a structural strip of the two exact
  finding-code strings that need it, the same technique as `mixxxlibPath`/`SOURCE_TYPES`
  below — see `_VALIDATE_PY` and `_strip`.
- `BACKEND_PRODUCT_WORDS` (`trilium`, `obsidian`, `etapi` — actual product names) DOES
  widen to the whole package, since a product name baked into the wrong place is
  precisely the class of bug this gate exists to catch.

**Exemptions, each named so a future widening cannot silently break it:**
- `backends/trilium/` — a Trilium backend may say "trilium" (brief).
- `config/` — the backend-selection layer names backends and adapters by design (brief).
- `cli/` — `--trilium`/`--obsidian` are real flags (brief).
- `errors.py` — §4.4 requires the exit-7 `CapabilityUnsupported` message to name Trilium
  and Obsidian by name (brief).
- `providers/` — judgment call, not in the brief's list, but required: this is the
  provider-implementation directory (`providers/spotify.py`, `providers/mixxx.py`, …),
  exactly as legitimate a place for "spotify"/"mixxx" as `backends/trilium/` is for
  "trilium". A literal reading of the brief's four-item exemption list, with no
  `providers/` carve-out, fails immediately and loudly on code nobody is asking to
  change — flagged in the task report as a brief gap filled in by necessity.
- `backends/registry.py` — judgment call, also not in the brief's list. Its own
  docstring says it is "the only module that names every backend", and it does so in
  real code (`if sel.backend == "trilium":`, `from songspindle.backends.trilium...`,
  `from songspindle.backends.trilium.etapi import EtapiClient`), not in comments the
  existing strip pass would remove. This is the same kind of backend-selection-by-design
  exemption the brief already grants `config/` for backend *selection*; `registry.py` is
  that same layer's backend *construction* half. Also flagged in the task report.

**Two mandatory single-identifier exemptions** (named explicitly, per the task brief,
so a future stricter regex cannot silently break code that is correct and frozen):
- `core/values.py`'s `mixxxlibPath` — a live schema identifier, sanctioned by §2.7
  (mixxxlib is a named black box) and mirrored by `ProviderConfig.mixxxlib_path`. With
  today's `\b`-bounded regex this does not actually match (no word boundary between
  "mixxx" and "lib"/"Path"), but the exemption is applied structurally (stripped before
  matching) rather than relying on that regex accident, exactly so a future widening
  (e.g. a plain substring search) cannot silently break it.
- `core/links.py`'s `SOURCE_TYPES` tuple (`bandcamp`, `beatport`, `juno`, …) — download
  *store* names, not SongSpindle providers or backends, inside a file that is a
  byte-identical mandated port (per its own module docstring) and so cannot be edited to
  appease a gate even if one of these words ever collided with a future PROVIDER/BACKEND
  word — it does not today.
"""
import re
import tokenize
from io import StringIO
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "src" / "songspindle"
CORE = PKG / "core"

# Fix round 2, Finding 1: the brief's original regex (`\b` on BOTH sides) has the same
# `\b`-boundary accident the two mandatory structural-strip exemptions below were
# hardened against — `\b` does not match between a word char and `_`, both being `\w`,
# so `\btrilium\b` does not fire on `session.marker.trilium_version` even though that is
# a real, live product name in real code. Dropped the TRAILING `\b` (kept the leading one,
# so a longer identifier like `mixxxlibPath`/`rekordboxxl` still needs its own exemption
# rather than silently matching a prefix of some unrelated word) — this is what actually
# caught `core/validate.py:72` (see module docstring, "Fix round 2" section below).
PROVIDER_WORDS = re.compile(r"(spotify|mixxx|rekordbox)", re.IGNORECASE)
BACKEND_PRODUCT_WORDS = re.compile(r"(trilium|obsidian|etapi)", re.IGNORECASE)
BACKEND_REPR_WORDS = re.compile(r"(branch|clone)", re.IGNORECASE)
# Controller fix, Ruling 137: the LEADING `\b` was the same hole as the trailing one, and
# dropping only the trailing half (Ruling 135) left it wide open. `\b` does not match between
# `_` and a word char in EITHER direction, so `\bclone` catches `clone_parents` but NOT
# `_clone_parents` — and a leading underscore is this codebase's own convention for a private
# name. `MIN_TRILIUM_VERSION`, `_TRILIUM_MIN_VERSION`, `noteClone` and `isMixxxRow` were all
# invisible too. My Ruling 135 probe tested `clone_parents`, the name this file's own comment
# happened to cite, rather than the shape the surrounding code actually favours — the same
# mistake as fixing the reproduction you were shown instead of the mechanism underneath.
# Both boundaries are now gone: these are plain case-insensitive substring searches. The
# argument is the same one Ruling 135 used for the suffix and it holds for the prefix: inside
# the non-exempt files, any identifier CONTAINING a provider or backend product name is a
# violation whatever surrounds it. The structural strips (mixxxlibPath, SOURCE_TYPES,
# config/records.py's mixxxlib, validate.py's finding codes and messages, tree.clones) are what
# keep the sanctioned uses passing, which is exactly why they were made structural.
# Also fixed here: `tokenize.TokenizeError` does not exist on this interpreter (it is
# `TokenError`), so the documented "unparseable file -> strip nothing" fallback could never run
# — evaluating the except clause raised AttributeError instead. The safety net had never been
# exercised.
      # core/-only; see module docstring
# Controller fix, Ruling 135: the TRAILING `\b` is dropped here for the same reason it was
# dropped from the two regexes above — it is exactly the hole that hid
# `session.marker.trilium_version` from this gate for the whole plan. `\bclone\b` cannot
# see `clone_parents`, `cloneOf` or `branch_id`, which are precisely the names a real
# representation leak into `core/` would carry. Dropping it is strictly stronger and
# introduces no false positive: every English word with these as a PREFIX ("cloned",
# "clones", "branching") would itself be a violation inside `core/`.
# Closing it costs exactly one narrow strip, below: the §4.4 feature identifier
# "tree.clones", which is a spec-defined FEATURE NAME, not a backend representation
# detail leaking into logic. Verified before changing this: the only two matches the
# tightened pattern adds across all of `core/` are that literal, in `features.py`'s
# FEATURES table and `validate.py`'s `F.enabled("tree.clones", …)` gate — and §2.5
# already confines capability checks to those two files, so scoping the strip to them
# is tighter than a global one and consistent with the constraint already in force.

# Directories where a provider name is legitimate by design.
# Fix round 2, Finding 4: `config/`/`cli/` dropped from here (kept below, for BACKEND
# names only, where `--trilium`/`--obsidian` are real flags) — verified by exhaustive
# grep that neither directory has any current real occurrence of a provider name, so
# carrying the exemption over from the backend-name list widened the blind spot for no
# demonstrated reason. `providers/` stays: it is a demonstrated, necessary exemption
# (`providers/spotify.py`/`providers/mixxx.py` exist and must say their own names).
PROVIDER_NAME_OK_DIRS = (PKG / "providers",)
# Directories/files where a backend PRODUCT name is legitimate by design.
BACKEND_NAME_OK_DIRS = (PKG / "backends" / "trilium", PKG / "config", PKG / "cli")
BACKEND_NAME_OK_FILES = (PKG / "errors.py", PKG / "backends" / "registry.py")

# Fix round 2, Finding 4, evidence for why the exemption could not simply stay removed
# outright: dropping `config/`/`cli/` from `PROVIDER_NAME_OK_DIRS` above immediately
# failed on `src/songspindle/config/records.py` — NOT a new leak, but `DEFAULT_MIXXXLIB_PATH
# = "mixxxlib"` (line 10), `mixxxlib_path: str = DEFAULT_MIXXXLIB_PATH` (line 23, the
# `ProviderConfig.mixxxlib_path` field `shared-interfaces.md` names explicitly), and
# `mixxxlib_path=a.get("mixxxlibPath") or DEFAULT_MIXXXLIB_PATH` (line 117) — the exact
# same §2.7-sanctioned "mixxxlib" identifier `core/values.py`'s own `mixxxlibPath`
# exemption already covers, just read here off the config note instead of declared in
# the schema. Grepped exhaustively (`grep -ni "mixxx\|spotify\|rekordbox"
# config/records.py`): these three lines are the ONLY occurrences in the whole file, all
# four of them a variant of the one sanctioned word "mixxxlib" — no stray provider-name
# leak. Rather than reinstating the whole-directory exemption Finding 4 just removed
# (which would re-widen the blind spot for every OTHER file in `config/`), this is one
# more narrow, named, file-scoped structural strip — the same technique already used
# three times above, now a fourth. `cli/` needed no equivalent addition: removing it from
# this list produced no failure at all.
_RECORDS_PY = PKG / "config" / "records.py"
FEATURE_TREE_CLONES = "tree.clones"              # §4.4 feature name (Ruling 135)
_FEATURE_NAME_FILES = (CORE / "features.py", CORE / "validate.py")

# The two mandatory single-identifier exemptions (see module docstring). Stripped out
# of the text before matching, by exact substring, scoped to the one file each lives in
# — so this can never accidentally exempt the same word elsewhere in the package.
_VALUES_PY = CORE / "values.py"
_LINKS_PY = CORE / "links.py"
_SOURCE_TYPES_LINE = re.compile(r'^SOURCE_TYPES = \([^)]*\)\s*$', re.MULTILINE)

# Fix round 2, Finding 3: `validate.py`'s branch/clone exemption used to skip the WHOLE
# FILE from `BACKEND_REPR_WORDS`, not just the two finding codes that legitimately need
# the words — and Finding 1 just showed this exact file is where a real leak hid unseen,
# so a file-wide carve-out here is no longer a defensible default. Scoped to exact
# substrings instead, the same structural-strip technique as `mixxxlibPath`/
# `SOURCE_TYPES` above: only `"relation-without-clone"` and `"clone-without-relation"`
# (the two §9.5 finding codes, used as string arguments to `add(...)`, never bare
# statements, so the comment/docstring strip alone does not remove them) are blanked,
# scoped to this one file. The third occurrence this file used to need an exemption for —
# the `note_ids` field's trailing comment "for clone checks" — no longer needs one at
# all: the tokenize-based `_strip` above removes every COMMENT token unconditionally now,
# where the old regex-based strip only removed a comment that was a WHOLE line by itself.
# `"tree.clones"` (the capability name string, line ~177) also needs no exemption: with
# `BACKEND_REPR_WORDS` keeping its trailing `\b` (deliberately, unlike the two product-
# name regexes above — see Finding 1's comment), "clone" has no word boundary before the
# following "s" in "clones", so it never matches there in the first place.
_VALIDATE_PY = CORE / "validate.py"


def _under(p: Path, dirs: tuple[Path, ...]) -> bool:
    return any(d == p or d in p.parents for d in dirs)


def _all_py_files() -> list[Path]:
    return sorted(p for p in PKG.rglob("*.py") if "__pycache__" not in p.parts)


# Fix round 2, Finding 2: `_strip` used to pair `"""`s with a non-greedy regex
# (`'"""[\s\S]*?"""'`). That is not Python's string grammar — it is blind to the
# difference between a real docstring and an ordinary string literal that merely
# contains `"""` as a substring, so two unrelated-looking assignments like
# `_A = 'x """ y'` and `_B = 'z """ w'` bracket and silently erase every line of REAL
# code between them, including a leak (confirmed on a scratch copy during review). It
# also only recognised `"""`, so a legitimate `'''...'''` docstring was never stripped
# and could spuriously fail the gate. Replaced with a token-level check: `tokenize` the
# file, blank every COMMENT token's span, and blank every STRING token's span that is a
# *bare expression statement* — the actual token-level shape of a docstring (module,
# class, or function: nothing else sits next to it but statement boundaries), never a
# string used as an operand (an assignment's RHS, an argument, part of an expression —
# those always have an operator/comma/paren/`=` immediately adjacent instead, which
# `return "mixxx"` below demonstrates: `"mixxx"` is NOT a bare statement, so it is never
# blanked and the gate still catches it).
_STATEMENT_BOUNDARY = frozenset({tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT})
_AFTER_BARE_STRING = frozenset({tokenize.NEWLINE, tokenize.ENDMARKER})


def _docstring_and_comment_spans(text: str) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    try:
        tokens = list(tokenize.generate_tokens(StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return []   # unparseable text (e.g. a deliberately malformed fixture) — strip nothing
    spans = [(t.start, t.end) for t in tokens if t.type == tokenize.COMMENT]
    significant = [t for t in tokens if t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.ENCODING)]
    for i, tok in enumerate(significant):
        if tok.type != tokenize.STRING:
            continue
        prev_tok = significant[i - 1] if i > 0 else None
        next_tok = significant[i + 1] if i + 1 < len(significant) else None
        prev_is_boundary = prev_tok is None or prev_tok.type in _STATEMENT_BOUNDARY
        next_is_boundary = next_tok is not None and next_tok.type in _AFTER_BARE_STRING
        if prev_is_boundary and next_is_boundary:
            spans.append((tok.start, tok.end))
    return spans


def _blank(text: str, spans: list[tuple[tuple[int, int], tuple[int, int]]]) -> str:
    """Replace each `(start, end)` span — `(row, col)` pairs exactly as `tokenize`
    reports them (1-indexed rows, 0-indexed cols) — with spaces, never deleting a
    newline, so every OTHER line keeps its original line number and column positions
    (needed by `_SOURCE_TYPES_LINE`'s `^...$`, applied after this function runs)."""
    lines = text.splitlines(keepends=True)
    for (sr, sc), (er, ec) in spans:
        if sr == er:
            line = lines[sr - 1]
            lines[sr - 1] = line[:sc] + " " * (ec - sc) + line[ec:]
            continue
        first = lines[sr - 1]
        tail = "\n" if first.endswith("\n") else ""
        lines[sr - 1] = first[:sc] + " " * (len(first) - sc - len(tail)) + tail
        for mid in range(sr, er - 1):
            line = lines[mid]
            tail = "\n" if line.endswith("\n") else ""
            lines[mid] = " " * (len(line) - len(tail)) + tail
        last = lines[er - 1]
        lines[er - 1] = " " * ec + last[ec:]
    return "".join(lines)


def _strip(p: Path) -> str:
    text = p.read_text(encoding="utf-8")
    text = _blank(text, _docstring_and_comment_spans(text))
    if p == _VALUES_PY:
        text = text.replace("mixxxlibPath", "")           # §2.7 mandatory exemption
    if p == _LINKS_PY:
        text = _SOURCE_TYPES_LINE.sub("", text)            # §9.6 mandatory exemption (verbatim port)
    if p == _RECORDS_PY:
        text = re.sub(r"mixxxlib", "", text, flags=re.IGNORECASE)   # §2.7 mandatory exemption; see Finding 4 comment above
    if p == _VALIDATE_PY:
        # Fix round 2, Finding 3, extended: the two finding CODES above are not the only
        # occurrence — the human-readable MESSAGE string on the same two `add(...)` calls
        # also legitimately describes the same clone/branch mismatch in prose
        # ("… has no clone branch", "clone under note {p} has no relation"). Running the
        # tightened check with only the finding codes stripped caught this immediately
        # (reported in the task response rather than reverting to a file-wide skip, per
        # the brief: "if something else in that file legitimately needs the words, report
        # it rather than widening back" — this is that report, folded into the same
        # structural-strip fix since it is exactly the same shape of legitimate use).
        text = text.replace("relation-without-clone", "").replace("clone-without-relation", "")
        text = text.replace("relation to note {p} has no clone branch", "")
        text = text.replace("clone under note {p} has no relation", "")
    if p in _FEATURE_NAME_FILES:
        text = text.replace(FEATURE_TREE_CLONES, "")   # §4.4 feature identifier (Ruling 135)
    return text


def test_no_provider_name_outside_legitimate_dirs():
    for p in _all_py_files():
        if _under(p, PROVIDER_NAME_OK_DIRS):
            continue
        text = _strip(p)
        assert not PROVIDER_WORDS.search(text), f"{p.relative_to(PKG)} names a provider"
        raw = p.read_text(encoding="utf-8")
        assert "songspindle.providers.spotify" not in raw and "songspindle.providers.mixxx" not in raw, \
            f"{p.relative_to(PKG)} imports a specific provider module"


def test_no_backend_name_outside_legitimate_dirs():
    for p in _all_py_files():
        if _under(p, BACKEND_NAME_OK_DIRS) or p in BACKEND_NAME_OK_FILES:
            continue
        text = _strip(p)
        assert not BACKEND_PRODUCT_WORDS.search(text), f"{p.relative_to(PKG)} names a backend product"


def test_no_backend_representation_detail_in_core():
    """`branch`/`clone` are Trilium note-tree vocabulary `core/` must never need —
    legitimately everywhere else a backend is implemented (see module docstring), so this
    check (unlike the product-name one above) is NOT widened past `core/`. `validate.py`'s
    two sanctioned finding codes are exempted structurally, by exact substring, inside
    `_strip` itself (Fix round 2, Finding 3) — not by skipping this whole file, so any
    OTHER "branch"/"clone" word anywhere else in `validate.py` is still caught here."""
    for p in CORE.glob("*.py"):
        assert not BACKEND_REPR_WORDS.search(_strip(p)), f"{p.name} names a backend representation detail"


def test_no_provider_name_in_core():
    """Kept for the exact wording the brief specified; subsumed by the widened test
    above, which already covers every file `CORE.glob("*.py")` would."""
    for p in CORE.glob("*.py"):
        assert not PROVIDER_WORDS.search(_strip(p)), f"{p.name} names a provider"
        assert "songspindle.providers.spotify" not in p.read_text() and "songspindle.providers.mixxx" not in p.read_text()


def test_no_backend_name_in_core():
    for p in CORE.glob("*.py"):
        text = _strip(p)
        assert not BACKEND_PRODUCT_WORDS.search(text), f"{p.name} names a backend product"
        assert not BACKEND_REPR_WORDS.search(text), f"{p.name} names a backend representation detail"
        assert "songspindle.backends" not in p.read_text(), f"{p.name} imports a backend"


def test_capabilities_only_in_features_and_validate():
    """Kept scoped to `core/` only — not widened. §2.5 names `core/features.py` and
    `core/validate.py` specifically; a backend necessarily branches on `Capability` to
    build `Library.capabilities`, and the CLI necessarily surfaces capability errors."""
    for p in CORE.glob("*.py"):
        if p.name in ("features.py", "validate.py"):
            continue
        assert "Capability" not in _strip(p) and "capabilities" not in _strip(p), f"{p.name} branches on a capability"


def test_never_prompts():
    """§2.9: the command never prompts — no TTY, decisions are exit codes plus choices
    on stderr. A one-line grep assertion across the whole package, per the brief's own
    self-review."""
    for p in _all_py_files():
        text = _strip(p)
        assert "input(" not in text, f"{p.relative_to(PKG)} calls input()"
        assert "typer.prompt" not in text and "click.prompt" not in text, f"{p.relative_to(PKG)} prompts interactively"
