"""§2.4, §2.5, §14: no provider name and no backend name anywhere in the package that
is not a legitimate, by-design place to say one — not just in `core/`.

**Why widened beyond `core/`.** A core/-only gate missed a provider name that was once
baked straight into `backends/interface.py` (`LibrarySpec.adapters = ("spotify", "mixxx")`
— since removed, Ruling 29) — the Storage Backend Interface, which IS the neutrality
boundary `core/` is built on top of. A leak there is just as real as a leak in `core/`
itself: nothing downstream can tell a provider-neutral `core/` from a provider-neutral
`core/` sitting on a Storage Backend Interface that silently assumes Spotify and Mixxx.
So this gate now scans the whole `src/tinkertune` package, carving out only the
directories/files where a backend or provider name is legitimate by design, and two
single, explicitly-named identifiers that are sanctioned exceptions.

**What stays `core/`-only, deliberately, and why.**
- The "no `tinkertune.backends` import" check and the "capabilities only in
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
  Within `core/` itself, `validate.py` gets a further, narrower exemption from this one
  check (and only this one): the spec names `validate` as the sole place the
  branch-versus-relation check lives (§4.4's capability table: `tree.clones` →
  `multi_parent` → `validate`; §9.5/§14: "a clone branch without its relation or a
  relation without its branch"), gated by the same `tree.clones` capability that routes
  through `core/features.py`'s `enabled()`. This is not a leak; it is the one core module
  the spec designates to compare backend-rendered clones against backend-neutral
  relations, exactly the same shape of exception §2.5 already grants `features.py` and
  `validate.py` for `Capability` itself.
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
  real code (`if sel.backend == "trilium":`, `from tinkertune.backends.trilium...`,
  `from tinkertune.backends.trilium.etapi import EtapiClient`), not in comments the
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
  *store* names, not TinkerTune providers or backends, inside a file that is a
  byte-identical mandated port (per its own module docstring) and so cannot be edited to
  appease a gate even if one of these words ever collided with a future PROVIDER/BACKEND
  word — it does not today.
"""
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "src" / "tinkertune"
CORE = PKG / "core"

PROVIDER_WORDS = re.compile(r"\b(spotify|mixxx|rekordbox)\b", re.IGNORECASE)
BACKEND_PRODUCT_WORDS = re.compile(r"\b(trilium|obsidian|etapi)\b", re.IGNORECASE)
BACKEND_REPR_WORDS = re.compile(r"\b(branch|clone)\b", re.IGNORECASE)   # core/-only; see module docstring

# Directories where a provider name is legitimate by design.
PROVIDER_NAME_OK_DIRS = (PKG / "providers", PKG / "config", PKG / "cli")
# Directories/files where a backend PRODUCT name is legitimate by design.
BACKEND_NAME_OK_DIRS = (PKG / "backends" / "trilium", PKG / "config", PKG / "cli")
BACKEND_NAME_OK_FILES = (PKG / "errors.py", PKG / "backends" / "registry.py")

# The two mandatory single-identifier exemptions (see module docstring). Stripped out
# of the text before matching, by exact substring, scoped to the one file each lives in
# — so this can never accidentally exempt the same word elsewhere in the package.
_VALUES_PY = CORE / "values.py"
_LINKS_PY = CORE / "links.py"
_SOURCE_TYPES_LINE = re.compile(r'^SOURCE_TYPES = \([^)]*\)\s*$', re.MULTILINE)


def _under(p: Path, dirs: tuple[Path, ...]) -> bool:
    return any(d == p or d in p.parents for d in dirs)


def _all_py_files() -> list[Path]:
    return sorted(p for p in PKG.rglob("*.py") if "__pycache__" not in p.parts)


def _strip(p: Path) -> str:
    text = p.read_text(encoding="utf-8")
    text = re.sub(r'"""[\s\S]*?"""', "", text)           # docstrings may cite the spec's or brief's words
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("#"))
    if p == _VALUES_PY:
        text = text.replace("mixxxlibPath", "")           # §2.7 mandatory exemption
    if p == _LINKS_PY:
        text = _SOURCE_TYPES_LINE.sub("", text)            # §9.6 mandatory exemption (verbatim port)
    return text


def test_no_provider_name_outside_legitimate_dirs():
    for p in _all_py_files():
        if _under(p, PROVIDER_NAME_OK_DIRS):
            continue
        text = _strip(p)
        assert not PROVIDER_WORDS.search(text), f"{p.relative_to(PKG)} names a provider"
        raw = p.read_text(encoding="utf-8")
        assert "tinkertune.providers.spotify" not in raw and "tinkertune.providers.mixxx" not in raw, \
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
    check (unlike the product-name one above) is NOT widened past `core/`. `validate.py`
    is the one further, narrower exemption inside `core/` itself — see module docstring
    (spec §4.4's capability table names it as the branch-versus-relation checker)."""
    for p in CORE.glob("*.py"):
        if p.name == "validate.py":
            continue
        assert not BACKEND_REPR_WORDS.search(_strip(p)), f"{p.name} names a backend representation detail"


def test_no_provider_name_in_core():
    """Kept for the exact wording the brief specified; subsumed by the widened test
    above, which already covers every file `CORE.glob("*.py")` would."""
    for p in CORE.glob("*.py"):
        assert not PROVIDER_WORDS.search(_strip(p)), f"{p.name} names a provider"
        assert "tinkertune.providers.spotify" not in p.read_text() and "tinkertune.providers.mixxx" not in p.read_text()


def test_no_backend_name_in_core():
    for p in CORE.glob("*.py"):
        text = _strip(p)
        assert not BACKEND_PRODUCT_WORDS.search(text), f"{p.name} names a backend product"
        if p.name != "validate.py":    # see test_no_backend_representation_detail_in_core
            assert not BACKEND_REPR_WORDS.search(text), f"{p.name} names a backend representation detail"
        assert "tinkertune.backends" not in p.read_text(), f"{p.name} imports a backend"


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
