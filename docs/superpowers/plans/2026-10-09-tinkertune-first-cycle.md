# TinkerTune First Cycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the `tinkertune` command, the Storage Backend Interface with its Trilium and Fake implementations, the Spotify and Mixxx (over mixxxlib) provider adapters, the gap pipeline (fetch → match → rank → sync → validate → status → queue → links → transitions) and the seven Claude Code skills, so that an empty Trilium library can be set up and kept in sync with the owner's Spotify playlists and Mixxx library.

**Architecture:** Below a provider snapshot everything is a pure function: `core/` computes a diff and a **write plan** (an ordered list of zone-tagged operations over backend-neutral records with memberships), and a `StorageBackend` renders that plan into notes. Trilium is reached through a thin ETAPI client; an in-memory Fake backend runs the whole pipeline in tests and is the conformance fixture. Providers are adapters behind `providers/interface.py`; Mixxx is read only through the `mixxxlib` executable. Skills read through MCP and write only through the command.

**Tech Stack:** Python 3.12+ (this laptop has 3.14.7; `python3 -m venv .venv`, `.venv/bin/pip`), `typer`, `requests`, `pyyaml`; dev: `pytest`. `src/` layout, console script `tinkertune`. Trilium 0.106.0 is running on this machine (minimum pinned at 0.104.0). zsh for any shell script.

**Spec:** `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` (a copy of the Trilium note *TinkerTune Design Spec*, revision 5). `§n` references below point into it. TuneTracker (`~/src/tunetracker`) is the reference implementation for everything the spec marks "unchanged"; its `docs/DESIGN.md` §6–§12, `docs/MATCHING.md`, `bin/lib/*.py` and `tests/` are read-only inputs to this plan.

## Global Constraints

Copied from the spec; every task's requirements include this section.

- **Code writes, agents read** (§2.1). Every note write goes through `tinkertune` and the Storage Backend Interface. Skills never write notes.
- **Ownership zones are disjoint and enforced at the interface** (§2.2, §4.2): system attributes rewritten each sync; owner attributes and bodies written once at creation; links append-only; notes never deleted or renamed. There is no rename, no delete, no body rewrite, no owner-attribute write after creation. The one sanctioned owner write is the state machine (`status`, `statusNote`, `recheckAfter`) through `transition`, `link add|reject` and sync's `→ playable` exception (§9.4); the plan models it as the `SetStatus` operation in zone `transition`.
- **Deterministic core** (§2.3): same snapshots + same current attributes ⇒ same write plan. **A second sync over unchanged inputs applies zero operations** (§9.4).
- **Provider-neutral core** (§2.4): no provider name in `core/`; containers keyed by `providerRole`, never by noun. **Backend-neutral core** (§2.5): no backend name in `core/`; capability checks only in `core/features.py` and `core/validate.py` (§4.4, §14).
- **Unsupported means stop and ask** (§2.6, §4.4): exit 7 naming feature and capability; no silent degradation.
- **mixxxlib is a black box subprocess** (§2.7): `--json`, exit codes, never prompting. TinkerTune never opens `mixxxdb.sqlite`.
- **Dry-run first** (§2.8): every writing command has `--dry-run` printing the exact write plan via `describe`.
- **The command never prompts** (§2.9): no TTY; decisions are exit codes plus choices on stderr.
- **The backend is required** (§2.10): every command opens the library first; unreachable ⇒ exit 6; no offline mode, no cache.
- **Idempotent under interruption** (§2.11, §4.2): `find` before every create; index entry written immediately after each create.
- **Backend selection order** (§3): flags → `TINKERTUNE.md` → default Trilium probe (`http://localhost:8080/etapi`, 2 s, token from `$TINKERTUNE_ETAPI_TOKEN` or `~/.config/tinkertune/etapi-token`, search `#tinkertuneLibrary`) → nothing. Step 3 serves read-only commands and `setup` only; a writing command without a marker exits 3 with exactly: `no TINKERTUNE.md here; run \`tinkertune setup --write-marker <noteId>\``.
- **Exit codes** (§10): 0 ok · 1 internal · 2 usage · 3 no library / not found · 4 validate findings · 5 locked · 6 backend unreachable or too old · 7 capability unsupported · 8 transition or link refused · 9 provider error.
- **Canonical values** (§4.2): one serialisation per declared type (`text`, `number`, `date`, `datetime`, `boolean`, `relation`), applied before both the hash and the write.
- **Ordering** (§4.2): albums, artists and containers are created before the songs whose memberships name them. Inside a branch-rendering backend, additions precede removals and the canonical home branch is never removed.
- **Label names are camelCase** (§6). **No label is inheritable** (§5.2). Mapped tags in `tag` (system); owner tags in `ownerTag` (never written by the tool).
- **State machine edges exactly as §9.4**; anything else refused with exit 8.
- **Matching per `docs/MATCHING.md` verbatim** (§9.2): identical normalised title AND a shared artist, or nothing. No fuzzy matching. Precedence: binding notes → ISRC → normalised match.
- **Scoring per `docs/SCORING.md`** (§9.3): weights 40/25/20/10/5, tiers A ≥70, B ≥50, C ≥30, D; order tier → score desc → ISRC asc; renormalise over declared signals; `scoreBasis` recorded; never compare across bases.
- **Links** (§9.6): pages never files; direct file URL ⇒ `rejected`, reason `direct file link — no source page`; FLAC-only ⇒ `rejected`, reason `FLAC only — not CDJ-playable`; an unparseable Links note is refused (exit 8), never overwritten. Link entry shape is TuneTracker's `links[]` entry unchanged.
- **Spotify** (§7.3): `/v1/playlists/{id}/items`, payload key `item`; one token bucket per process at `rateLimitPerMinute` (default 30); never more than that many requests in any sliding minute; a 429 backs off for `Retry-After` and halves the bucket for the rest of the run; every request counted in the fetch report.
- **Lock** (§5.4, §8): writing commands take the local `state/.lock` and set `#tinkertuneLock=<holder>|<expiry ISO 8601>` on the library note; expiry one hour; exit 5 while an unexpired lock exists; `unlock --force` clears a stale one.
- **Never:** downloading audio; storing direct file URLs; writing to Spotify, the music library or beets config; writing to the Mixxx database; fuzzy matching; auto-purchase; AI in classification; exceeding the configured Spotify rate (§1.1).
- **Fixtures, never live APIs** in tests (§14). The Trilium conformance suite runs only when `TINKERTUNE_TEST_ETAPI_URL` is set, otherwise it is skipped, never faked.
- Shell scripts are zsh (`#!/usr/bin/zsh`). Never `sudo`.
- Commit after every task. Commit messages end with `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`.

## Decisions this plan makes (the spec's §15 open items, plus gaps found while planning)

1. **ETAPI client: thin in-house client over `requests`** (`backends/trilium/etapi.py`). `trilium-py` 1.4.0 covers the endpoints but depends on BeautifulSoup4, markdown2, pillow, loguru, tqdm, natsort, dateutil; the backend needs eleven endpoints and the tests want a fake transport that records exact calls. Verified against the ETAPI OpenAPI and source (`apps/server/src/etapi/*.ts`, TriliumNext main): search `GET /etapi/notes` has `limit` but **no offset**, and omitting `limit` returns every match (so "paged search" is one call per type, bounded by the timing test); note objects carry `attributes` from `note.getAttributes()`, which **includes inherited and template attributes**, so the backend filters to owned attributes by `attribute.noteId == note.noteId`; `PATCH /etapi/attributes/{id}` can change a label's value but **not a relation's value**, so a relation change is delete + create.
2. **Minimum Trilium version 0.104.0** (dashboards and Preact render notes arrived in v0.104.0; this machine runs 0.106.0, installed from `triliumnext-bin`). `TriliumBackend.MIN_VERSION = (0, 104, 0)`.
3. **Labels verified in the 0.106.0 in-app help:** `#viewType=table|board|dashboard`, `#board:groupBy=<label>` (or `~relation`), `#searchString` on a `search` note, `#hidePromotedAttributes`, `#hideChildrenOverview` (hides the child list under a note, not the tree), attribute definitions `#label:name="promoted,single,number"` / `#relation:name="promoted,single"`, `~template` (template attributes are inherited by instances), `~child:template`, `~renderNote`. Table column selection/order/width and dashboard widget layout are attachments (the help says collections store that configuration "as attachments"), so they stay the owner's. **"Children hidden from the tree"** has no label in Trilium; the plan satisfies it by creating the collections' branches collapsed (`isExpanded: false`) and by labelling the per-song system children (`Sync details`, `Links`) `#archived` so they vanish from the tree and from default search while every tool search passes `includeArchivedNotes=true`. The live conformance test asserts `list("song")` and `read_links` still see them.
4. **The `transition` zone.** §4.2's table has no owner-attribute write, but §9.4 requires `transition`, `link add|reject` and sync's `→ playable` exception to change `status`. The plan adds the `SetStatus` operation (zone `transition`) restricted to `status`, `statusNote`, `recheckAfter`; this is a spec amendment the summary flags.
5. **`setup` creation options.** §10 lists `setup [--write-marker NOTEID] [--refresh-views]`; §12 says the setup skill "creates their configuration notes through the command". The plan gives `setup` these extra options: `--parent NOTEID [--title T]` (create a new library note under a parent), `--add-provider KEY=VALUE…`, `--add-pair KEY=VALUE…`, `--add-tag-mapping KEY=VALUE…` (create one configuration note each from the type's template). A tag mapping's `~container` points at a Source Container note the owner creates from the template (the collection carries `~child:template`), filling `provider`, `containerNoun`, `containerId`; sync adopts it by identity.
6. **Auto bindings are not persisted.** TuneTracker wrote every fresh match into `bindings.yaml`; the spec's precedence is binding notes → ISRC → normalised match (§9.2) and "bindings are notes". The diff re-derives fresh matches each run; only owner `Binding` notes (`match` / `notMatch`) are memory.
7. **Fake backend persistence.** `backend: fake` with `fake_state: <path>` in `TINKERTUNE.md` makes the Fake backend persist to a JSON file, so CLI tests (and the interrupted-sync test) can run commands as separate invocations. It is test-only and documented as such.
8. **`etapi_url` on this laptop.** The desktop app serves ETAPI on `http://127.0.0.1:37840/etapi` (the `TRILIUM_PORT` of the Electron build), not `:8080`; `setup --write-marker` records whatever `--etapi-url` was given, and the §3 step-3 probe keeps the spec's default. The owner creates an ETAPI token in Trilium (Options → ETAPI) and stores it at `~/.config/tinkertune/etapi-token`.

## File structure

```
tinkertune/
├── pyproject.toml                    package, console script, pytest config
├── .gitignore                        .venv/ __pycache__/ .pytest_cache/ state/ reports/ dist/
├── README.md  CLAUDE.md
├── .claude-plugin/plugin.json  marketplace.json
├── docs/
│   ├── superpowers/specs/…  superpowers/plans/…
│   ├── MATCHING.md                   verbatim from TuneTracker
│   ├── SCORING.md                    the §9.3 numbers (Task 17)
│   ├── PROVIDERS.md  FALLBACK.md     adapted from TuneTracker (Task 25)
├── src/tinkertune/
│   ├── __init__.py  __main__.py  errors.py
│   ├── cli/
│   │   ├── __init__.py               Typer app, global options, exit-code mapping (one place)
│   │   ├── _context.py               open_session(): selection → backend.open → config → features gate → locks
│   │   ├── backend_cmd.py setup.py fetch.py sync.py validate.py status.py queue.py link.py transition.py index_cmd.py unlock.py test_cmd.py
│   ├── core/
│   │   ├── values.py                 AttrType, AttrDef, SCHEMA (§6), canonical(), parse(), system_hash()
│   │   ├── records.py                Ref, Memberships, Record, identity helpers
│   │   ├── features.py               Capability, FEATURES, check(), enabled()
│   │   ├── plan.py                   operations, PlanReport, build_plan()
│   │   ├── normalize.py match.py score.py state_machine.py links.py   ports
│   │   ├── bindings.py               BindingSet from Binding notes
│   │   ├── diff.py                   compute_pair_diff(), diff.json shape
│   │   ├── render.py                 Sync details HTML, dashboard text widgets
│   │   ├── report.py                 SyncReport from a PlanReport
│   │   ├── validate.py status.py queue.py
│   ├── backends/
│   │   ├── interface.py              StorageBackend, Library, LibrarySpec, PlanObserver, LockInfo, LinksDoc
│   │   ├── fake.py                   FakeBackend (in-memory, optional JSON persistence)
│   │   └── trilium/
│   │       ├── etapi.py              EtapiClient
│   │       ├── backend.py            TriliumBackend
│   │       ├── schema.py             template definitions, roles of tool-owned notes
│   │       ├── views.py              collections, Pipeline, dashboard widgets, refresh
│   │       └── widgets/burn-down.jsx next-up.jsx bundles.jsx
│   ├── providers/
│   │   ├── interface.py              AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot, Adapter, load_adapter
│   │   ├── snapshot.py ratelimit.py  ports
│   │   ├── spotify.py mixxx.py
│   ├── config/
│   │   ├── marker.py                 TINKERTUNE.md
│   │   ├── selection.py              §3 order
│   │   └── records.py                ProviderConfig, PairConfig, TagMappingConfig, CrateRuleConfig, BindingConfig, LibraryConfig, load_config()
│   └── state/
│       ├── paths.py index.py leases.py lock.py
├── skills/{setup,fetch,sync,validate,status,research,import}/SKILL.md
└── tests/
    ├── conftest.py helpers.py
    ├── fixtures/spotify/…  fixtures/mixxxlib/…  fixtures/timing/make_timing_fixture.py
    ├── bin/mixxxlib                  fake executable (python)
    ├── conformance/suite.py test_fake.py test_trilium_live.py
    └── test_*.py
```

Each file has one responsibility; `core/` never imports `backends/`, `providers/`, `config/` or `state/` (only `errors.py`); `backends/` and `providers/` import `core/` records; `cli/` wires everything.

## Shared interfaces (defined once, used by every task)

These signatures are the contract between tasks. A task that defines one of them is named in brackets.

```python
# errors.py [Task 1]
class TinkerTuneError(Exception): exit_code = 1
class UsageError(TinkerTuneError): exit_code = 2
class NoLibraryError(TinkerTuneError): exit_code = 3
class ValidationFindings(TinkerTuneError): exit_code = 4
class LockedError(TinkerTuneError): exit_code = 5
class BackendUnreachable(TinkerTuneError): exit_code = 6
class CapabilityUnsupported(TinkerTuneError): exit_code = 7   # .feature, .capability
class RefusedError(TinkerTuneError): exit_code = 8
class ProviderError(TinkerTuneError): exit_code = 9

# core/values.py [Task 2]
class AttrType(str, Enum): TEXT NUMBER DATE DATETIME BOOLEAN RELATION
class Zone(str, Enum): SYSTEM OWNER
@dataclass(frozen=True) class AttrDef: name: str; type: AttrType; zone: Zone; multi: bool = False
SCHEMA: dict[str, tuple[AttrDef, ...]]            # keys: song album artist source_container library_container provider pair tag_mapping crate_rule binding
CONTENT_TYPES = ("album", "artist", "source_container", "library_container", "song")   # creation order
CONFIG_TYPES = ("provider", "pair", "tag_mapping", "crate_rule", "binding")
def attr_def(type_: str, name: str) -> AttrDef | None          # provider-id labels (<adapter>TrackId etc.) resolve dynamically
def canonical(d: AttrDef, value) -> str | list[str] | None
def parse(d: AttrDef, raw: str | list[str]) -> Any
def canonical_attributes(type_: str, attrs: dict) -> dict[str, str | list[str]]
def system_hash(type_: str, attrs: dict, memberships: "Memberships") -> str

# core/records.py [Task 3]
@dataclass(frozen=True) class Ref: type: str; identity: str
LIBRARY_REF = Ref("library", "")
@dataclass(frozen=True) class Memberships: album: Ref | None = None; artists: tuple[Ref, ...] = (); wanted_in: tuple[Ref, ...] = (); playable_in: tuple[Ref, ...] = (); paired: tuple[Ref, ...] = ()
@dataclass class Record: type: str; identity: str; note_id: str | None; title: str; attributes: dict[str, Any]; memberships: Memberships; relations: dict[str, tuple[str, ...]]; system_children: dict[str, str]; inheritable_labels: tuple[str, ...]; has_template: bool
def song_identity(isrc, provider, item_id) -> str; album_identity(provider, album_id, name) -> str; artist_identity(provider, artist_id, name) -> str; container_identity(provider, container_id) -> str

# core/features.py [Task 3]
class Capability(str, Enum): MULTI_PARENT="multi_parent"; INTERACTIVE_WIDGETS="interactive_widgets"; COLLECTION_VIEWS="collection_views"
FEATURES: dict[str, frozenset[Capability]]
def check(features: Iterable[str], capabilities: frozenset[Capability]) -> None     # raises CapabilityUnsupported
def enabled(feature: str, capabilities: frozenset[Capability]) -> bool

# core/plan.py operations [Task 4]
@dataclass(frozen=True) class SystemChild: title: str; content: str; mime: str
@dataclass(frozen=True) class Create: ref: Ref; title: str; body: str; attributes: dict; memberships: Memberships; children: tuple[SystemChild, ...] = ()
@dataclass(frozen=True) class SetSystemAttributes: ref: Ref; attributes: dict; hand_edits: tuple[tuple[str, Any, Any], ...] = ()
@dataclass(frozen=True) class SetMemberships: ref: Ref; memberships: Memberships
@dataclass(frozen=True) class SetSystemNote: ref: Ref; title: str; content: str; mime: str = "text/html"
@dataclass(frozen=True) class SetStatus: ref: Ref; status: str; actor: str; extra: dict; reason: str
@dataclass(frozen=True) class AppendLink: ref: Ref; link: dict
@dataclass(frozen=True) class RejectLink: ref: Ref; url: str; reason: str
@dataclass(frozen=True) class SetView: name: str; params: dict
Op = Create | SetSystemAttributes | SetMemberships | SetSystemNote | SetStatus | AppendLink | RejectLink | SetView
@dataclass(frozen=True) class OpResult: op: Op; action: str; note_id: str | None; detail: str   # action ∈ created updated unchanged refused existing
PlanReport = list[OpResult]
def zone(op: Op) -> str
def describe_line(r: OpResult) -> str

# backends/interface.py [Task 4]
@dataclass(frozen=True) class Library: backend: str; library_id: str; title: str; capabilities: frozenset[Capability]; version: str | None; roles: dict[str, str]   # roles: tool-owned note role → note id
@dataclass(frozen=True) class LibrarySpec: title: str; parent_id: str | None; adapters: tuple[str, ...] = ("spotify", "mixxx")
@dataclass(frozen=True) class LockInfo: holder: str; expires_at: str
@dataclass(frozen=True) class LinksDoc: ok: bool; links: list[dict]; error: str | None
class PlanObserver(Protocol):
    def created(self, op: Create, note_id: str, children: dict[str, str]) -> None: ...
    def applied(self, result: OpResult) -> None: ...
class StorageBackend(ABC):
    name: str
    def open(self) -> Library
    def list(self, type_: str) -> list[Record]
    def find(self, type_: str, identity: str) -> Record | None
    def read_links(self, record: Record) -> LinksDoc
    def describe(self, plan: list[Op]) -> PlanReport
    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport
    def setup(self, spec: LibrarySpec) -> Library
    def refresh_views(self) -> list[str]
    def lock(self, holder: str, ttl_seconds: int) -> LockInfo
    def unlock(self, holder: str, force: bool = False) -> None
    def lock_status(self) -> LockInfo | None
    def create_config(self, type_: str, title: str, attributes: dict, relations: dict[str, str]) -> str   # setup only

# config/records.py [Task 6]
@dataclass(frozen=True) class ProviderConfig: note_id; name; adapter; roles: tuple[str,...]; nouns: tuple[str,...]; credential_file; rate_limit_per_minute: int | None; mixxxlib_path; settings_path; library_root; beets_config
@dataclass(frozen=True) class ContainerRef: provider: ProviderConfig; noun: str; container_id: str
@dataclass(frozen=True) class PairConfig: note_id; pair_id; enabled: bool; source: ContainerRef; library: ContainerRef; note: str
@dataclass(frozen=True) class TagMappingConfig: note_id; container_note_id: str; tag_value: str; enabled: bool; pair_note_id: str | None
@dataclass(frozen=True) class BindingConfig: note_id; kind; source_item_id; library_item_ids: tuple[str,...]; song_note_id: str | None; note
@dataclass(frozen=True) class WantedContainer: ref: ContainerRef; pair: PairConfig; tag_values: tuple[str, ...]; is_pair_source: bool
@dataclass class LibraryConfig: providers: dict[str, ProviderConfig]; pairs: dict[str, PairConfig]; tag_mappings: list[TagMappingConfig]; crate_rules: list[Record]; bindings: list[BindingConfig]; problems: list[str]
def load_config(backend: StorageBackend) -> LibraryConfig
def resolve_pair(config: LibraryConfig, pair_id: str | None) -> PairConfig
def wanted_containers(config: LibraryConfig, pair: PairConfig, containers: list[Record]) -> list[WantedContainer]

# providers/interface.py [Task 12]
@dataclass(frozen=True) class AdapterCapabilities: roles: frozenset[str]; nouns: frozenset[str]; signals: frozenset[str]; writable_membership: bool
@dataclass(frozen=True) class ContainerInfo: container_id: str; name: str; item_count: int | None = None; parent_id: str | None = None
@dataclass class CanonicalRecord: provider; provider_item_id; isrc; title; artists; album; duration_ms; added_at; position; local_path=None; filetype=None; bpm=None; key=None
@dataclass class Snapshot: provider: str; noun: str; container_id: str; name: str; records: list[CanonicalRecord]; meta: dict
class Adapter(ABC):
    def __init__(self, provider: ProviderConfig, role: str)
    def describe(self) -> AdapterCapabilities
    def list_containers(self, noun) -> list[ContainerInfo]; fetch_container(self, noun, container_id) -> Snapshot; fetch_signals(self, skip=frozenset()) -> dict[str, list[CanonicalRecord]]; set_members(self, noun, container_id, track_ids) -> None
    request_count: int
def load_adapter(provider: ProviderConfig, role: str) -> Adapter

# state [Task 8]
class StatePaths: root, marker_path, state_dir, snapshot_path(provider, noun, container_id), signals_dir(provider), signal_path(provider, name), diff_path(pair_id), index_path, leases_path, lock_path, reports_dir
class Index: load(path) -> Index; save(); get(ref) -> dict | None; put(ref, note_id, hash, tags, children); note_id_for(ref); known_ids() -> dict[Ref, str]; entries_of(type) -> dict[identity, entry]
```

---

# Phase A — Foundation

### Task 1: Repository scaffold, errors and exit codes

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `README.md`, `CLAUDE.md`, `src/tinkertune/__init__.py`, `src/tinkertune/__main__.py`, `src/tinkertune/errors.py`, `src/tinkertune/cli/__init__.py`, `tests/conftest.py`, `docs/MATCHING.md`
- Test: `tests/test_errors.py`, `tests/test_cli_smoke.py`

**Interfaces:**
- Produces: `errors.py` classes listed in *Shared interfaces*; `cli.app` (a `typer.Typer`), `cli.main(argv) -> int` which maps every `TinkerTuneError` to its `exit_code` and any other exception to 1.

- [ ] **Step 1: Create the package skeleton and venv**

```bash
cd ~/src/tinkertune
mkdir -p src/tinkertune/{cli,core,backends/trilium/widgets,providers,config,state} tests/fixtures skills .claude-plugin docs
cat > pyproject.toml <<'EOF'
[build-system]
requires = ["setuptools>=69"]
build-backend = "setuptools.build_meta"

[project]
name = "tinkertune"
version = "0.1.0"
description = "DJ library management on a knowledge-management backend: diff what you love against what you can play, rank the gap, research sources, keep Trilium in sync."
requires-python = ">=3.12"
dependencies = ["typer>=0.12", "requests>=2.31", "pyyaml>=6.0"]

[project.optional-dependencies]
dev = ["pytest>=8"]

[project.scripts]
tinkertune = "tinkertune.cli:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
"tinkertune.backends.trilium" = ["widgets/*.jsx"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-q"
markers = ["timing: measures operation counts and wall time", "live: needs TINKERTUNE_TEST_ETAPI_URL"]
EOF
cat > .gitignore <<'EOF'
.venv/
__pycache__/
.pytest_cache/
*.egg-info/
dist/
state/
reports/
TINKERTUNE.md
EOF
python3 -m venv .venv && .venv/bin/pip install -q -e '.[dev]'
cp ~/src/tunetracker/docs/MATCHING.md docs/MATCHING.md
```

`docs/MATCHING.md` is copied verbatim (§9.2); only its two module paths differ now (`src/tinkertune/core/normalize.py`, `core/match.py`) and the filename section no longer applies — leave the text as is and add one line at the top: `> Verbatim from TuneTracker. Module paths are now src/tinkertune/core/normalize.py and core/match.py; the Filenames section does not apply on Trilium.`

- [ ] **Step 2: Write the failing tests**

`tests/conftest.py`:
```python
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """No test may pick up the owner's real library or token."""
    for var in ("TINKERTUNE_ETAPI_TOKEN", "TINKERTUNE_HOLDER", "TINKERTUNE_TEST_ETAPI_URL"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES
```

`tests/test_errors.py`:
```python
import pytest
from tinkertune import errors


@pytest.mark.parametrize("cls,code", [
    (errors.TinkerTuneError, 1), (errors.UsageError, 2), (errors.NoLibraryError, 3),
    (errors.ValidationFindings, 4), (errors.LockedError, 5), (errors.BackendUnreachable, 6),
    (errors.CapabilityUnsupported, 7), (errors.RefusedError, 8), (errors.ProviderError, 9),
])
def test_exit_codes(cls, code):
    assert cls.exit_code == code


def test_capability_unsupported_names_feature_and_capability():
    e = errors.CapabilityUnsupported("dashboard.widgets", "interactive_widgets")
    assert e.feature == "dashboard.widgets" and e.capability == "interactive_widgets"
    assert "dashboard.widgets" in str(e) and "interactive_widgets" in str(e)
    assert "Trilium" in str(e) and "Obsidian" in str(e)


def test_choices_render_on_separate_lines():
    e = errors.NoLibraryError("several libraries", choices=("abc: Lib A", "def: Lib B"))
    assert str(e) == "several libraries\n  - abc: Lib A\n  - def: Lib B"
```

`tests/test_cli_smoke.py`:
```python
from typer.testing import CliRunner
from tinkertune import __version__
from tinkertune.cli import app, main

runner = CliRunner()


def test_version_flag():
    r = runner.invoke(app, ["--version"])
    assert r.exit_code == 0 and __version__ in r.output


def test_main_maps_errors(monkeypatch, capsys):
    from tinkertune import errors
    import tinkertune.cli as cli

    def boom():
        raise errors.LockedError("locked by x until y")
    monkeypatch.setattr(cli, "_run", lambda argv: boom())
    assert main(["sync"]) == 5
    assert "locked by x until y" in capsys.readouterr().err


def test_main_maps_unexpected_to_1(monkeypatch, capsys):
    import tinkertune.cli as cli
    monkeypatch.setattr(cli, "_run", lambda argv: 1 / 0)
    assert main(["sync"]) == 1
    assert "internal error" in capsys.readouterr().err
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_errors.py tests/test_cli_smoke.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tinkertune.errors'` (or the cli import).

- [ ] **Step 4: Implement**

`src/tinkertune/__init__.py`:
```python
__version__ = "0.1.0"
```

`src/tinkertune/__main__.py`:
```python
import sys
from tinkertune.cli import main

sys.exit(main())
```

`src/tinkertune/errors.py`:
```python
"""Every failure the command can report, one class per §10 exit code.

The command never prompts: a decision is an exit code plus the choices,
rendered one per line so a skill can relay them to the owner.
"""
from __future__ import annotations


class TinkerTuneError(Exception):
    exit_code = 1

    def __init__(self, message: str, choices: tuple[str, ...] | list[str] = ()):
        self.message = message
        self.choices = tuple(choices)
        super().__init__(message)

    def __str__(self) -> str:
        if not self.choices:
            return self.message
        return self.message + "".join(f"\n  - {c}" for c in self.choices)


class UsageError(TinkerTuneError):
    exit_code = 2


class NoLibraryError(TinkerTuneError):
    exit_code = 3


class ValidationFindings(TinkerTuneError):
    exit_code = 4


class LockedError(TinkerTuneError):
    exit_code = 5


class BackendUnreachable(TinkerTuneError):
    exit_code = 6


class CapabilityUnsupported(TinkerTuneError):
    """The §4.4 stop-and-ask case: the message names the feature and the capability."""
    exit_code = 7

    def __init__(self, feature: str, capability: str):
        self.feature = feature
        self.capability = capability
        super().__init__(
            f"feature {feature!r} needs capability {capability!r}, which the active backend lacks; "
            f"set up Trilium or an Obsidian vault that supports it",
            choices=("set up Trilium", "set up an Obsidian vault"),
        )


class RefusedError(TinkerTuneError):
    exit_code = 8


class ProviderError(TinkerTuneError):
    exit_code = 9
```

`src/tinkertune/cli/__init__.py` (the only place exit codes are mapped; commands are registered in later tasks):
```python
"""Typer application. One module per command; exit-code mapping lives here and nowhere else."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import typer

from tinkertune import __version__
from tinkertune.errors import TinkerTuneError


@dataclass
class Globals:
    trilium: bool = False
    obsidian: bool = False
    pair: str | None = None
    cwd: Path = Path.cwd()


app = typer.Typer(add_completion=False, no_args_is_help=True, rich_markup_mode=None,
                  help="DJ library management on a knowledge-management backend.")


def _version(value: bool) -> None:
    if value:
        typer.echo(f"tinkertune {__version__}")
        raise typer.Exit(0)


@app.callback()
def _root(
    ctx: typer.Context,
    trilium: bool = typer.Option(False, "--trilium", help="use the Trilium backend"),
    obsidian: bool = typer.Option(False, "--obsidian", help="use the Obsidian backend (deferred)"),
    pair: str | None = typer.Option(None, "--pair", help="pair id (default: the only enabled pair)"),
    version: bool = typer.Option(False, "--version", callback=_version, is_eager=True),
) -> None:
    ctx.obj = Globals(trilium=trilium, obsidian=obsidian, pair=pair, cwd=Path.cwd())


def _run(argv: list[str] | None) -> int:
    try:
        app(args=argv, standalone_mode=False)
    except typer.Exit as e:
        return int(e.exit_code)
    except SystemExit as e:  # click usage errors
        return int(e.code or 0)
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv if argv is not None else sys.argv[1:])
    except TinkerTuneError as exc:
        print(f"tinkertune: {exc}", file=sys.stderr)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 — anything else is a bug and exit 1
        print(f"tinkertune: internal error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
```

Click usage errors (unknown option, missing argument) surface as `SystemExit(2)`, which is the §10 usage code; the `UsageError` class covers the semantic cases.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_errors.py tests/test_cli_smoke.py -v`
Expected: PASS (4 + 3 tests). `.venv/bin/tinkertune --version` prints `tinkertune 0.1.0`.

- [ ] **Step 6: README and CLAUDE.md stubs, then commit**

`README.md`: title, one paragraph from the spec's §1, "Install: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`", "Run tests: `.venv/bin/pytest`", and a pointer to `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md`. `CLAUDE.md`: three lines — the spec path, "run `.venv/bin/pytest` before claiming anything works", "shell scripts are zsh".

```bash
git add -A
git commit -m "feat: scaffold the tinkertune package, exit codes and CLI entry point

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 2: Attribute schema and canonical values (`core/values.py`)

**Files:**
- Create: `src/tinkertune/core/__init__.py`, `src/tinkertune/core/values.py`
- Test: `tests/test_values.py`

**Interfaces:**
- Produces: `AttrType`, `Zone`, `AttrDef`, `SCHEMA`, `CONTENT_TYPES`, `CONFIG_TYPES`, `IDENTITY_LABEL = "identity"`, `attr_def()`, `canonical()`, `parse()`, `canonical_attributes()`, `system_attributes()`, `owner_attributes()`, `system_hash()`, `provider_id_labels(adapter)`.
- Consumed by: every later task that reads or writes attributes.

- [ ] **Step 1: Write the failing tests**

`tests/test_values.py`:
```python
import pytest
from tinkertune.core import values as v


def test_schema_covers_every_type_in_spec_section_6():
    assert set(v.SCHEMA) == {"song", "album", "artist", "source_container", "library_container",
                             "provider", "pair", "tag_mapping", "crate_rule", "binding"}
    song = {d.name: d for d in v.SCHEMA["song"]}
    assert song["score"].type is v.AttrType.NUMBER and song["score"].zone is v.Zone.SYSTEM
    assert song["status"].zone is v.Zone.OWNER
    assert song["artistNames"].multi and song["tag"].multi and song["ownerTag"].multi
    assert song["ownerTag"].zone is v.Zone.OWNER
    assert song["releaseDate"].type is v.AttrType.DATE and song["addedAt"].type is v.AttrType.DATETIME
    assert song["exclude"].type is v.AttrType.BOOLEAN
    assert song["identity"].zone is v.Zone.SYSTEM


def test_content_types_are_in_creation_order():
    assert v.CONTENT_TYPES == ("album", "artist", "source_container", "library_container", "song")


def test_provider_id_labels_are_dynamic():
    assert v.provider_id_labels("spotify") == ("spotifyTrackId", "spotifyAlbumId", "spotifyArtistId", "spotifyPath")
    d = v.attr_def("song", "mixxxTrackId")
    assert d is not None and d.multi and d.zone is v.Zone.SYSTEM and d.type is v.AttrType.TEXT
    assert v.attr_def("song", "nonsenseLabel") is None


@pytest.mark.parametrize("type_,name,value,expected", [
    ("song", "score", 86, "86"), ("song", "score", 86.0, "86"), ("song", "bpm", 128.5, "128.5"),
    ("song", "bpm", 128.0, "128"), ("song", "exclude", True, "true"), ("song", "exclude", False, "false"),
    ("song", "releaseDate", "2018-11-29", "2018-11-29"), ("song", "releaseDate", "2023", "2023-01-01"),
    ("song", "addedAt", "2026-08-26T19:20:02Z", "2026-08-26T19:20:02Z"),
    ("song", "addedAt", "2026-08-26T19:20:02.123+00:00", "2026-08-26T19:20:02Z"),
    ("song", "title", "  Koto ", "Koto"), ("song", "isrc", None, None),
    ("song", "artistNames", ["CloZee", "LSDREAM"], ["CloZee", "LSDREAM"]),
    ("song", "tag", {"color/white", "color/blue"}, ["color/blue", "color/white"]),
])
def test_canonical_serialisation(type_, name, value, expected):
    assert v.canonical(v.attr_def(type_, name), value) == expected


def test_canonical_rejects_wrong_types():
    with pytest.raises(ValueError):
        v.canonical(v.attr_def("song", "score"), "eighty")
    with pytest.raises(ValueError):
        v.canonical(v.attr_def("song", "releaseDate"), "yesterday")


@pytest.mark.parametrize("type_,name,raw,expected", [
    ("song", "score", "86", 86), ("song", "bpm", "128.5", 128.5), ("song", "exclude", "true", True),
    ("song", "durationMs", "264031", 264031), ("song", "artistNames", ["A", "B"], ["A", "B"]),
    ("song", "title", "Koto", "Koto"),
])
def test_parse_round_trips(type_, name, raw, expected):
    d = v.attr_def(type_, name)
    assert v.parse(d, raw) == expected
    assert v.canonical(d, v.parse(d, raw)) == raw


def test_canonical_attributes_drops_nones_and_keeps_multi_order():
    out = v.canonical_attributes("song", {"score": 7, "isrc": None, "artistNames": ["B", "A"]})
    assert out == {"score": "7", "artistNames": ["B", "A"]}


def test_system_and_owner_split():
    attrs = {"score": 1, "status": "missing", "ownerTag": ["x"], "tag": ["color/white"]}
    assert set(v.system_attributes("song", attrs)) == {"score", "tag"}
    assert set(v.owner_attributes("song", attrs)) == {"status", "ownerTag"}


def test_system_hash_is_stable_and_sensitive():
    from tinkertune.core.records import Memberships, Ref
    m = Memberships(album=Ref("album", "spotify:1"), artists=(Ref("artist", "spotify:a"),))
    h1 = v.system_hash("song", {"score": 86, "status": "missing"}, m)
    h2 = v.system_hash("song", {"score": 86.0, "status": "sourced"}, m)   # owner attr ignored, 86.0 == "86"
    h3 = v.system_hash("song", {"score": 87}, m)
    assert h1 == h2 != h3 and h1.startswith("sha256:")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_values.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'tinkertune.core.values'`.

- [ ] **Step 3: Implement `core/values.py`**

`src/tinkertune/core/__init__.py` is empty. `src/tinkertune/core/values.py`:
```python
"""The §6 attribute schema and the one canonical serialisation per type (§4.2).

Every attribute has a declared type and zone. `canonical()` is applied before
both the hash and the write, so a value read back never differs from what was
written. Provider-scoped id labels (`spotifyTrackId`, `mixxxPath`, …) are not
listed by name — `core/` must not know a provider — they are recognised by shape.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.core.records import Memberships


class AttrType(str, Enum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    DATETIME = "datetime"
    BOOLEAN = "boolean"
    RELATION = "relation"


class Zone(str, Enum):
    SYSTEM = "system"
    OWNER = "owner"


@dataclass(frozen=True)
class AttrDef:
    name: str
    type: AttrType
    zone: Zone
    multi: bool = False


S, O = Zone.SYSTEM, Zone.OWNER
T, N, D, DT, B, R = AttrType.TEXT, AttrType.NUMBER, AttrType.DATE, AttrType.DATETIME, AttrType.BOOLEAN, AttrType.RELATION

IDENTITY_LABEL = "identity"
SYSTEM_LABEL = "tinkertuneSystem"
TYPE_LABEL = "tinkertuneType"

_CONTAINER_BASE = (
    AttrDef("identity", T, S), AttrDef("provider", T, S), AttrDef("providerRole", T, S), AttrDef("containerNoun", T, S),
    AttrDef("containerId", T, S), AttrDef("containerName", T, S), AttrDef("pair", T, S, multi=True),
    AttrDef("trackCount", N, S), AttrDef("lastFetched", DT, S), AttrDef("snapshotHash", T, S),
)

SCHEMA: dict[str, tuple[AttrDef, ...]] = {
    "song": (
        AttrDef("identity", T, S), AttrDef("isrc", T, S), AttrDef("title", T, S), AttrDef("artistNames", T, S, multi=True),
        AttrDef("albumName", T, S), AttrDef("releaseDate", D, S), AttrDef("durationMs", N, S), AttrDef("normKey", T, S),
        AttrDef("bpm", N, S), AttrDef("key", T, S), AttrDef("direction", T, S), AttrDef("pair", T, S, multi=True),
        AttrDef("addedAt", DT, S), AttrDef("containerPosition", N, S), AttrDef("score", N, S), AttrDef("tier", T, S),
        AttrDef("scoreBasis", T, S), AttrDef("scoredAt", DT, S), AttrDef("snapshotHash", T, S), AttrDef("tag", T, S, multi=True),
        AttrDef("ownerTag", T, O, multi=True), AttrDef("status", T, O), AttrDef("statusNote", T, O), AttrDef("exclude", B, O),
        AttrDef("excludeReason", T, O), AttrDef("recheckAfter", D, O), AttrDef("ownerRating", N, O),
    ),
    "album": (
        AttrDef("identity", T, S), AttrDef("albumName", T, S), AttrDef("albumType", T, S), AttrDef("releaseDate", D, S),
        AttrDef("totalTracks", N, S), AttrDef("knownTracks", N, S), AttrDef("coverUrl", T, S), AttrDef("queuedTracks", N, S),
        AttrDef("playableTracks", N, S),
    ),
    "artist": (
        AttrDef("identity", T, S), AttrDef("artistName", T, S), AttrDef("libraryCount", N, S), AttrDef("affinityPoints", N, S),
        AttrDef("isTopArtist", B, S), AttrDef("queuedCount", N, S),
    ),
    "source_container": _CONTAINER_BASE + (
        AttrDef("distinctIsrcs", N, S), AttrDef("duplicateReleases", N, S), AttrDef("episodesSkipped", N, S),
        AttrDef("localFiles", N, S), AttrDef("oldestAdded", DT, S), AttrDef("newestAdded", DT, S),
    ),
    "library_container": _CONTAINER_BASE + (
        AttrDef("trackRows", N, S), AttrDef("formats", T, S, multi=True), AttrDef("missingBpm", N, S), AttrDef("pathsVerified", N, S),
        AttrDef("pathsMissing", N, S), AttrDef("sourceOnlyCount", N, S), AttrDef("libraryOnlyCount", N, S), AttrDef("overlapCount", N, S),
    ),
    "provider": (
        AttrDef("providerName", T, O), AttrDef("adapter", T, O), AttrDef("roles", T, O, multi=True), AttrDef("nouns", T, O, multi=True),
        AttrDef("credentialFile", T, O), AttrDef("rateLimitPerMinute", N, O), AttrDef("mixxxlibPath", T, O),
        AttrDef("settingsPath", T, O), AttrDef("libraryRoot", T, O), AttrDef("beetsConfig", T, O),
    ),
    "pair": (
        AttrDef("pairId", T, O), AttrDef("enabled", B, O), AttrDef("sourceNoun", T, O), AttrDef("sourceContainerId", T, O),
        AttrDef("libraryNoun", T, O), AttrDef("libraryContainerId", T, O), AttrDef("note", T, O),
    ),
    "tag_mapping": (AttrDef("tagValue", T, O), AttrDef("enabled", B, O)),
    "crate_rule": (
        AttrDef("crateName", T, O), AttrDef("criteria", T, O), AttrDef("matchMode", T, O), AttrDef("enabled", B, O),
        AttrDef("family", T, O), AttrDef("tagPrefix", T, O), AttrDef("minSize", N, O), AttrDef("maxSize", N, O),
        AttrDef("namePattern", T, O), AttrDef("separator", T, O), AttrDef("members", N, S), AttrDef("missing", N, S),
    ),
    "binding": (AttrDef("kind", T, O), AttrDef("sourceItemId", T, O), AttrDef("libraryItemId", T, O, multi=True), AttrDef("note", T, O)),
}

# Relations per type: name → (multi, membership field or None). The core carries
# memberships as a record (§4.2); config relations are plain note ids.
RELATIONS: dict[str, dict[str, bool]] = {
    "song": {"album": False, "artist": True, "wantedIn": True, "playableIn": True},
    "album": {"albumArtist": True},
    "artist": {},
    "source_container": {"pairedContainer": True},
    "library_container": {"pairedContainer": True},
    "provider": {},
    "pair": {"sourceProvider": False, "libraryProvider": False},
    "tag_mapping": {"container": False, "pair": False},
    "crate_rule": {"generatedCrate": False},
    "binding": {"song": False},
}

CONTENT_TYPES = ("album", "artist", "source_container", "library_container", "song")   # creation order (§4.2)
CONFIG_TYPES = ("provider", "pair", "tag_mapping", "crate_rule", "binding")
CONTAINER_TYPES = ("source_container", "library_container")

_PROVIDER_ID = re.compile(r"^([a-z][a-z0-9]*)(TrackId|AlbumId|ArtistId|Path)$")
_PROVIDER_ID_MULTI = {"TrackId": True, "AlbumId": False, "ArtistId": True, "Path": True}
_PROVIDER_ID_TYPES = {"song": ("TrackId", "AlbumId", "ArtistId", "Path"), "album": ("AlbumId",), "artist": ("ArtistId",)}


def provider_id_labels(adapter: str) -> tuple[str, ...]:
    return tuple(f"{adapter}{suffix}" for suffix in ("TrackId", "AlbumId", "ArtistId", "Path"))


def attr_def(type_: str, name: str) -> AttrDef | None:
    for d in SCHEMA.get(type_, ()):
        if d.name == name:
            return d
    m = _PROVIDER_ID.match(name)
    if m and m.group(2) in _PROVIDER_ID_TYPES.get(type_, ()):
        return AttrDef(name, T, S, multi=_PROVIDER_ID_MULTI[m.group(2)])
    return None


def _num(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"number expected, got {value!r}")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return repr(value) if isinstance(value, float) else str(value)


def _date(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    s = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return s + "-01"
    if re.fullmatch(r"\d{4}", s):
        return s + "-01-01"
    raise ValueError(f"date expected (YYYY, YYYY-MM or YYYY-MM-DD), got {value!r}")


def _datetime(value: Any) -> str:
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError as exc:
            raise ValueError(f"datetime expected (ISO 8601), got {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _one(d: AttrDef, value: Any) -> str:
    if d.type is N:
        return _num(value)
    if d.type is D:
        return _date(value)
    if d.type is DT:
        return _datetime(value)
    if d.type is B:
        if not isinstance(value, bool):
            raise ValueError(f"boolean expected, got {value!r}")
        return "true" if value else "false"
    return str(value).strip()


def canonical(d: AttrDef, value: Any) -> str | list[str] | None:
    """The one serialisation per declared type. `None` means "absent"."""
    if value is None:
        return None
    if d.multi:
        if isinstance(value, (str, bytes)):
            value = [value]
        items = [_one(d, x) for x in value if x is not None]
        if isinstance(value, (set, frozenset)):
            items = sorted(items)
        return [x for x in items if x != ""]
    out = _one(d, value)
    return None if out == "" else out


def parse(d: AttrDef, raw: str | list[str] | None) -> Any:
    if raw is None:
        return None
    if d.multi:
        return [parse(AttrDef(d.name, d.type, d.zone, False), x) for x in (raw if isinstance(raw, list) else [raw])]
    if isinstance(raw, list):
        raw = raw[0] if raw else None
        if raw is None:
            return None
    if d.type is N:
        try:
            return int(raw)
        except ValueError:
            return float(raw)
    if d.type is B:
        return raw == "true"
    return raw


def canonical_attributes(type_: str, attrs: dict[str, Any]) -> dict[str, str | list[str]]:
    out: dict[str, str | list[str]] = {}
    for name, value in attrs.items():
        d = attr_def(type_, name)
        if d is None:
            raise ValueError(f"{type_} has no attribute {name!r}")
        c = canonical(d, value)
        if c is not None and c != []:
            out[name] = c
    return out


def system_attributes(type_: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in attrs.items() if (d := attr_def(type_, k)) and d.zone is S}


def owner_attributes(type_: str, attrs: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in attrs.items() if (d := attr_def(type_, k)) and d.zone is O}


def system_hash(type_: str, attrs: dict[str, Any], memberships: "Memberships") -> str:
    """Hash of the canonical system attributes and memberships (§4.2 hand-edit detection)."""
    payload = {
        "attributes": canonical_attributes(type_, system_attributes(type_, attrs)),
        "memberships": memberships.as_dict(),
    }
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def definitions(type_: str) -> Iterable[AttrDef]:
    return SCHEMA[type_]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_values.py -v`
Expected: all PASS except `test_system_hash_is_stable_and_sensitive`, which needs Task 3's `Memberships` (it fails on the import). That is expected; Task 3 makes it green.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core tests/test_values.py
git commit -m "feat(core): attribute schema and canonical value serialisation

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 3: Records, memberships, identities and the feature table

**Files:**
- Create: `src/tinkertune/core/records.py`, `src/tinkertune/core/features.py`
- Test: `tests/test_records.py`, `tests/test_features.py`

**Interfaces:**
- Produces: `Ref`, `LIBRARY_REF`, `Memberships` (with `as_dict()`, `targets()`), `Record`, `song_identity`, `album_identity`, `artist_identity`, `container_identity`, `WHOLE_LIBRARY_ID = "*"`; `Capability`, `FEATURES`, `check`, `enabled`.

- [ ] **Step 1: Write the failing tests**

`tests/test_records.py`:
```python
from tinkertune.core.records import (Memberships, Record, Ref, album_identity, artist_identity,
                                     container_identity, song_identity)


def test_identities():
    assert song_identity("CA5KR1841691", "spotify", "5smz") == "isrc:CA5KR1841691"
    assert song_identity(None, "spotify", "5smz") == "spotify:5smz"
    assert song_identity("", "mixxx", "551") == "mixxx:551"
    assert album_identity("spotify", "3t5", "Evasion") == "spotify:3t5"
    assert album_identity("mixxx", None, "Évasion (Deluxe)") == "name:evasiondeluxe"
    assert artist_identity("spotify", "1fd3", "Apashe") == "spotify:1fd3"
    assert artist_identity("mixxx", None, "CloZée") == "name:clozee"
    assert container_identity("spotify", "3QxQ") == "spotify:3QxQ"
    assert container_identity("mixxx", "*") == "mixxx:*"


def test_memberships_are_hashable_and_serialisable():
    m = Memberships(album=Ref("album", "spotify:3t5"), artists=(Ref("artist", "spotify:1"), Ref("artist", "spotify:2")),
                    wanted_in=(Ref("source_container", "spotify:pl"),), playable_in=())
    assert m.as_dict() == {"album": "album:spotify:3t5", "artists": ["artist:spotify:1", "artist:spotify:2"],
                           "wanted_in": ["source_container:spotify:pl"], "playable_in": [], "paired": []}
    assert set(m.targets()) == {Ref("album", "spotify:3t5"), Ref("artist", "spotify:1"), Ref("artist", "spotify:2"),
                                Ref("source_container", "spotify:pl")}
    assert hash(m) == hash(Memberships.from_dict(m.as_dict()))


def test_record_defaults():
    r = Record(type="song", identity="isrc:X", note_id=None, title="A - B", attributes={"status": "missing"})
    assert r.memberships == Memberships() and r.relations == {} and r.system_children == {} and r.has_template is True
```

`tests/test_features.py`:
```python
import pytest
from tinkertune.core.features import FEATURES, Capability, check, enabled
from tinkertune.errors import CapabilityUnsupported

ALL = frozenset(Capability)


def test_feature_table_matches_spec_4_4():
    assert FEATURES == {
        "dashboard.widgets": frozenset({Capability.INTERACTIVE_WIDGETS}),
        "views.collections": frozenset({Capability.COLLECTION_VIEWS}),
        "pipeline.board": frozenset({Capability.COLLECTION_VIEWS}),
        "tree.clones": frozenset({Capability.MULTI_PARENT}),
    }


def test_check_passes_with_all_capabilities():
    check(["dashboard.widgets", "views.collections"], ALL)


def test_first_miss_names_feature_and_capability():
    with pytest.raises(CapabilityUnsupported) as e:
        check(["views.collections", "dashboard.widgets"], ALL - {Capability.INTERACTIVE_WIDGETS})
    assert e.value.feature == "dashboard.widgets" and e.value.capability == "interactive_widgets"


def test_unknown_feature_is_a_bug():
    with pytest.raises(KeyError):
        check(["no.such.feature"], ALL)


def test_enabled():
    assert enabled("tree.clones", ALL) and not enabled("tree.clones", ALL - {Capability.MULTI_PARENT})
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_records.py tests/test_features.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

`src/tinkertune/core/records.py`:
```python
"""Backend-neutral records (§4.1) and the memberships record (§4.2).

The core never mentions branches, clones or parents: a song's memberships are
its album, its artists, the containers it is wanted in and the containers it
is playable in, named by `Ref` (type + identity), never by a backend id.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from tinkertune.core.normalize import normalize_artists, normalize_title

WHOLE_LIBRARY_ID = "*"


@dataclass(frozen=True, order=True)
class Ref:
    type: str
    identity: str

    def key(self) -> str:
        return f"{self.type}:{self.identity}"

    @classmethod
    def from_key(cls, key: str) -> "Ref":
        t, _, ident = key.partition(":")
        return cls(t, ident)


LIBRARY_REF = Ref("library", "")


@dataclass(frozen=True)
class Memberships:
    album: Ref | None = None
    artists: tuple[Ref, ...] = ()
    wanted_in: tuple[Ref, ...] = ()
    playable_in: tuple[Ref, ...] = ()
    paired: tuple[Ref, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "album": self.album.key() if self.album else None,
            "artists": [r.key() for r in self.artists],
            "wanted_in": [r.key() for r in self.wanted_in],
            "playable_in": [r.key() for r in self.playable_in],
            "paired": [r.key() for r in self.paired],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Memberships":
        return cls(
            album=Ref.from_key(d["album"]) if d.get("album") else None,
            artists=tuple(Ref.from_key(k) for k in d.get("artists", [])),
            wanted_in=tuple(Ref.from_key(k) for k in d.get("wanted_in", [])),
            playable_in=tuple(Ref.from_key(k) for k in d.get("playable_in", [])),
            paired=tuple(Ref.from_key(k) for k in d.get("paired", [])),
        )

    def targets(self) -> tuple[Ref, ...]:
        out: list[Ref] = []
        if self.album:
            out.append(self.album)
        out.extend(self.artists)
        out.extend(self.wanted_in)
        out.extend(self.playable_in)
        out.extend(self.paired)
        return tuple(dict.fromkeys(out))

    # Relation name per field, in the order the §6 tables list them.
    FIELDS = (("album", "album"), ("artists", "artist"), ("wanted_in", "wantedIn"), ("playable_in", "playableIn"),
              ("paired", "pairedContainer"))

    def by_relation(self) -> dict[str, tuple[Ref, ...]]:
        """Relation name → targets, for backends to render."""
        return {
            "album": (self.album,) if self.album else (),
            "artist": self.artists,
            "wantedIn": self.wanted_in,
            "playableIn": self.playable_in,
            "pairedContainer": self.paired,
        }


@dataclass
class Record:
    """One note as the core sees it: typed attributes (parsed), memberships, backend id."""
    type: str
    identity: str
    note_id: str | None
    title: str
    attributes: dict[str, Any]
    memberships: Memberships = field(default_factory=Memberships)
    relations: dict[str, tuple[str, ...]] = field(default_factory=dict)   # config relations: name → target note ids
    system_children: dict[str, str] = field(default_factory=dict)         # "Sync details" / "Links" → note id
    inheritable_labels: tuple[str, ...] = ()                                # for validate (§5.2)
    has_template: bool = True                                               # for validate (§9.5)

    @property
    def ref(self) -> Ref:
        return Ref(self.type, self.identity)


def _norm_name(name: str) -> str:
    return normalize_title(name, ())


def song_identity(isrc: str | None, provider: str, item_id: str) -> str:
    return f"isrc:{isrc}" if isrc else f"{provider}:{item_id}"


def album_identity(provider: str, album_id: str | None, name: str) -> str:
    return f"{provider}:{album_id}" if album_id else f"name:{_norm_name(name)}"


def artist_identity(provider: str, artist_id: str | None, name: str) -> str:
    if artist_id:
        return f"{provider}:{artist_id}"
    parts = sorted(normalize_artists(name))
    return "name:" + ("".join(parts) if len(parts) == 1 else _norm_name(name))


def container_identity(provider: str, container_id: str) -> str:
    return f"{provider}:{container_id}"
```

`records.py` imports `core/normalize.py`, which is ported in Task 16. To keep Task 3 green on its own, port `normalize.py` **now**: copy `~/src/tunetracker/bin/lib/normalize.py` to `src/tinkertune/core/normalize.py` unchanged (it has no `lib.` imports) and copy `~/src/tunetracker/tests/test_normalize.py` to `tests/test_normalize.py`, replacing `from lib.normalize import` with `from tinkertune.core.normalize import`. Task 16 then only ports `match`, `state_machine`, `links`.

`src/tinkertune/core/features.py`:
```python
"""The §4.4 capability and feature tables, and the exit-7 gate.

This module and `core/validate.py` are the only places in `core/` allowed to
look at a capability (enforced by tests/test_independence.py).
"""
from __future__ import annotations

from enum import Enum
from typing import Iterable

from tinkertune.errors import CapabilityUnsupported


class Capability(str, Enum):
    MULTI_PARENT = "multi_parent"
    INTERACTIVE_WIDGETS = "interactive_widgets"
    COLLECTION_VIEWS = "collection_views"


FEATURES: dict[str, frozenset[Capability]] = {
    "dashboard.widgets": frozenset({Capability.INTERACTIVE_WIDGETS}),
    "views.collections": frozenset({Capability.COLLECTION_VIEWS}),
    "pipeline.board": frozenset({Capability.COLLECTION_VIEWS}),
    "tree.clones": frozenset({Capability.MULTI_PARENT}),
}


def check(features: Iterable[str], capabilities: frozenset[Capability]) -> None:
    """Raise CapabilityUnsupported for the first feature whose requirement is missing."""
    for feature in features:
        for cap in sorted(FEATURES[feature], key=lambda c: c.value):
            if cap not in capabilities:
                raise CapabilityUnsupported(feature, cap.value)


def enabled(feature: str, capabilities: frozenset[Capability]) -> bool:
    return FEATURES[feature] <= capabilities
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_records.py tests/test_features.py tests/test_values.py tests/test_normalize.py -v`
Expected: PASS, including the hash test deferred from Task 2.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core tests/test_records.py tests/test_features.py tests/test_normalize.py
git commit -m "feat(core): records, memberships, identities, normalize port and the feature gate

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 4: Write-plan operations, the Storage Backend Interface, the Fake backend and the conformance suite

**Files:**
- Create: `src/tinkertune/core/plan.py` (operations and `PlanReport` only; `build_plan` comes in Task 19), `src/tinkertune/backends/__init__.py`, `src/tinkertune/backends/interface.py`, `src/tinkertune/backends/fake.py`, `tests/conformance/__init__.py`, `tests/conformance/suite.py`, `tests/conformance/test_fake.py`
- Test: `tests/test_plan_ops.py`, `tests/conformance/test_fake.py`

**Interfaces:**
- Produces: everything under `core/plan.py operations` and `backends/interface.py` in *Shared interfaces*; `FakeBackend(path=None, capabilities=ALL)`; `tests/conformance/suite.py` exposing `run_all(make_backend)` where `make_backend()` returns a fresh backend already `setup()` with a `LibrarySpec`.

- [ ] **Step 1: Write the failing tests**

`tests/test_plan_ops.py`:
```python
from tinkertune.core.plan import (AppendLink, Create, OpResult, RejectLink, SetMemberships, SetStatus,
                                  SetSystemAttributes, SetSystemNote, SetView, describe_line, zone)
from tinkertune.core.records import Memberships, Ref

R = Ref("song", "isrc:X")


def test_zones_follow_spec_4_2():
    assert zone(Create(R, "t", "b", {}, Memberships())) == "creation"
    assert zone(SetSystemAttributes(R, {})) == "system"
    assert zone(SetMemberships(R, Memberships())) == "system"
    assert zone(SetSystemNote(R, "Sync details", "<p/>")) == "system note"
    assert zone(AppendLink(R, {})) == "links" and zone(RejectLink(R, "u", "r")) == "links"
    assert zone(SetStatus(R, "sourced", "agent", {}, "link add")) == "transition"
    assert zone(SetView("songs", {})) == "views"


def test_describe_line_is_one_line_per_op():
    r = OpResult(Create(R, "A - B", "", {}, Memberships()), "created", "n1", "")
    assert describe_line(r) == "CREATE   song isrc:X  'A - B'"
    r = OpResult(SetSystemAttributes(R, {"score": 7}, hand_edits=(("score", 5, 7),)), "updated", "n1", "score")
    assert describe_line(r) == "UPDATE   song isrc:X  score  [hand edit: score 5 → 7]"
    r = OpResult(SetMemberships(R, Memberships()), "unchanged", "n1", "")
    assert describe_line(r) == "KEEP     song isrc:X  memberships"
```

`tests/conformance/suite.py` (the suite every backend passes; it is plain functions so both the Fake test and the live Trilium test can call them):
```python
"""Backend conformance suite (§14). Call every `check_*` with a fresh backend
that `setup()` has already run on. Each check is independent."""
from __future__ import annotations

import json

from tinkertune.backends.interface import LibrarySpec, StorageBackend
from tinkertune.core.features import Capability
from tinkertune.core.plan import (AppendLink, Create, RejectLink, SetMemberships, SetStatus, SetSystemAttributes,
                                  SetSystemNote, SystemChild)
from tinkertune.core.records import LIBRARY_REF, Memberships, Ref
from tinkertune.errors import LockedError, RefusedError

SPEC = LibrarySpec(title="Conformance Library", parent_id=None)
ALBUM = Ref("album", "spotify:alb1")
ARTIST = Ref("artist", "spotify:art1")
SRC = Ref("source_container", "spotify:pl1")
LIB = Ref("library_container", "mixxx:*")
SONG = Ref("song", "isrc:CA5KR1841691")


def _seed_plan():
    return [
        Create(ALBUM, "Apashe - Majesty", "<p>album</p>", {"identity": ALBUM.identity, "albumName": "Majesty", "knownTracks": 1}, Memberships()),
        Create(ARTIST, "Apashe", "<p>artist</p>", {"identity": ARTIST.identity, "artistName": "Apashe"}, Memberships()),
        Create(SRC, "World Bass Extended", "<p/>", {"identity": SRC.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "pl1", "containerName": "World Bass Extended"}, Memberships()),
        Create(LIB, "Mixxx library", "<p/>", {"identity": LIB.identity, "provider": "mixxx", "providerRole": "library",
                                              "containerNoun": "library", "containerId": "*", "containerName": "Mixxx library"}, Memberships()),
        Create(SONG, "Apashe - Majesty (CloZee Remix)", "<p>song</p>",
               {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix", "artistNames": ["Apashe", "CloZee"],
                "score": 86, "tier": "A", "status": "missing", "exclude": False, "tag": ["color/white"]},
               Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(SRC,)),
               children=(SystemChild("Sync details", "<p>tier A</p>", "text/html"), SystemChild("Links", json.dumps({"links": []}), "application/json"))),
    ]


def check_capabilities_declared(b: StorageBackend):
    lib = b.open()
    assert isinstance(lib.capabilities, frozenset) and all(isinstance(c, Capability) for c in lib.capabilities)
    assert lib.library_id and lib.roles.get("songs") and lib.roles.get("pipeline") and lib.roles.get("templates")


def check_create_find_and_list(b: StorageBackend):
    b.open()
    rep = b.apply(_seed_plan(), {}, None)
    assert [r.action for r in rep] == ["created"] * 5
    found = b.find("song", SONG.identity)
    assert found is not None and found.note_id == rep[-1].note_id and found.title == "Apashe - Majesty (CloZee Remix)"
    assert found.attributes["score"] == 86 and found.attributes["artistNames"] == ["Apashe", "CloZee"]
    assert found.attributes["status"] == "missing" and found.attributes["exclude"] is False
    assert found.memberships == Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(SRC,))
    assert set(found.system_children) == {"Sync details", "Links"}
    assert found.has_template and found.inheritable_labels == ()
    songs = b.list("song")
    assert [s.identity for s in songs] == [SONG.identity]
    assert b.find("song", "isrc:NOPE") is None
    # a second apply of the same plan creates nothing: find() guards every create
    rep2 = b.apply(_seed_plan(), {}, None)
    assert [r.action for r in rep2] == ["existing"] * 5 and len(b.list("song")) == 1


def check_describe_never_writes(b: StorageBackend):
    b.open()
    rep = b.describe(_seed_plan())
    assert [r.action for r in rep] == ["created"] * 5
    assert b.list("song") == [] and b.list("album") == []


def check_system_attributes_and_hand_edit_overwrite(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
                                              "artistNames": ["Apashe", "CloZee"], "score": 90, "tier": "A", "tag": []})], {}, None)
    assert rep[0].action == "updated"
    r = b.find("song", SONG.identity)
    assert r.attributes["score"] == 90 and "tag" not in r.attributes
    assert r.attributes["status"] == "missing", "owner attributes are untouched by a system write"
    rep = b.apply([SetSystemAttributes(SONG, {"identity": SONG.identity, "isrc": "CA5KR1841691", "title": "Majesty - CloZee Remix",
                                              "artistNames": ["Apashe", "CloZee"], "score": 90, "tier": "A"})], {}, None)
    assert rep[0].action == "unchanged"


def check_memberships_add_before_remove(b: StorageBackend):
    lib = b.open()
    b.apply(_seed_plan(), {}, None)
    other = Ref("source_container", "spotify:pl2")
    b.apply([Create(other, "White", "<p/>", {"identity": other.identity, "provider": "spotify", "providerRole": "source",
                                              "containerNoun": "playlist", "containerId": "pl2", "containerName": "White"}, Memberships())], {}, None)
    m = Memberships(album=ALBUM, artists=(ARTIST,), wanted_in=(other,), playable_in=(LIB,))
    rep = b.apply([SetMemberships(SONG, m)], {}, None)
    assert rep[0].action == "updated"
    assert b.find("song", SONG.identity).memberships == m
    if Capability.MULTI_PARENT in lib.capabilities:
        parents = b.parents_of(b.find("song", SONG.identity).note_id)     # test hook, every backend provides it
        assert parents == {lib.roles["songs"], b.find("album", ALBUM.identity).note_id, b.find("artist", ARTIST.identity).note_id,
                           b.find("source_container", other.identity).note_id, b.find("library_container", LIB.identity).note_id}
    rep = b.apply([SetMemberships(SONG, m)], {}, None)
    assert rep[0].action == "unchanged"
    # the canonical home branch survives an empty memberships record
    b.apply([SetMemberships(SONG, Memberships())], {}, None)
    assert b.find("song", SONG.identity) is not None


def check_system_note(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([SetSystemNote(SONG, "Sync details", "<p>tier B</p>")], {}, None)
    assert rep[0].action == "updated"
    assert b.read_system_note(SONG, "Sync details") == "<p>tier B</p>"            # test hook
    rep = b.apply([SetSystemNote(SONG, "Sync details", "<p>tier B</p>")], {}, None)
    assert rep[0].action == "unchanged"
    rep = b.apply([SetSystemNote(LIBRARY_REF, "Last sync", "<p>never</p>")], {}, None)
    assert rep[0].action in ("updated", "created")
    assert b.read_system_note(LIBRARY_REF, "Last sync") == "<p>never</p>"


def check_links_append_only_and_refusal(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    link = {"url": "https://apashe.bandcamp.com/album/majesty", "link_kind": "page", "release_scope": "album", "source_type": "bandcamp",
            "trust": 5, "quality": 5, "formats": ["aiff"], "price": "$7", "status": "candidate", "found_at": "2026-10-09"}
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "updated"
    assert b.apply([AppendLink(SONG, link)], {}, None)[0].action == "unchanged"
    doc = b.read_links(b.find("song", SONG.identity))
    assert doc.ok and doc.links == [link]
    assert b.apply([RejectLink(SONG, link["url"], "scam")], {}, None)[0].action == "updated"
    doc = b.read_links(b.find("song", SONG.identity))
    assert doc.links[0]["status"] == "rejected" and doc.links[0]["rejected_reason"] == "scam"
    assert b.apply([RejectLink(SONG, "https://nowhere.example/x", "r")], {}, None)[0].action == "refused"
    b.corrupt_links(SONG)                                                        # test hook: writes non-JSON into the Links note
    assert not b.read_links(b.find("song", SONG.identity)).ok
    rep = b.apply([AppendLink(SONG, link)], {}, None)
    assert rep[0].action == "refused" and "parse" in rep[0].detail


def check_status_transition_zone(b: StorageBackend):
    b.open()
    b.apply(_seed_plan(), {}, None)
    rep = b.apply([SetStatus(SONG, "sourced", "agent", {}, "link add")], {}, None)
    assert rep[0].action == "updated" and b.find("song", SONG.identity).attributes["status"] == "sourced"
    rep = b.apply([SetStatus(SONG, "unavailable", "owner", {"statusNote": "gone", "recheckAfter": "2027-01-01"}, "owner")], {}, None)
    r = b.find("song", SONG.identity)
    assert r.attributes["status"] == "unavailable" and r.attributes["recheckAfter"] == "2027-01-01"


def check_lock(b: StorageBackend):
    b.open()
    info = b.lock("laptop:1", 3600)
    assert info.holder == "laptop:1" and b.lock_status().holder == "laptop:1"
    try:
        b.lock("desktop:2", 3600)
        raise AssertionError("second holder must be refused")
    except LockedError as e:
        assert "laptop:1" in str(e)
    b.lock("laptop:1", 3600)              # re-entrant for the same holder
    b.unlock("laptop:1")
    assert b.lock_status() is None
    b.lock("laptop:1", 0)                 # already expired
    b.lock("desktop:2", 3600)             # expired lock is taken over
    b.unlock("laptop:1", force=True)
    assert b.lock_status() is None


def check_views_and_refresh(b: StorageBackend):
    lib = b.open()
    for role in ("songs", "albums", "artists", "sourceContainers", "libraryContainers", "pipeline", "config", "templates",
                 "providers", "pairs", "tagMappings", "crateRules", "bindings"):
        assert role in lib.roles, role
    touched = b.refresh_views()
    assert isinstance(touched, list)
    assert b.open().roles == lib.roles, "refresh recreates labels, never notes the owner may have arranged"


def check_config_create_and_list(b: StorageBackend):
    b.open()
    pid = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                 "nouns": ["playlist"], "rateLimitPerMinute": 30}, {})
    lid = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                               "nouns": ["crate", "playlist", "library"]}, {})
    b.create_config("pair", "world-bass", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1",
                                           "libraryNoun": "crate", "libraryContainerId": "1"}, {"sourceProvider": pid, "libraryProvider": lid})
    pairs = b.list("pair")
    assert len(pairs) == 1 and pairs[0].attributes["enabled"] is True
    assert pairs[0].relations == {"sourceProvider": (pid,), "libraryProvider": (lid,)}
    assert {p.attributes["providerName"] for p in b.list("provider")} == {"spotify", "mixxx"}


ALL_CHECKS = [check_capabilities_declared, check_create_find_and_list, check_describe_never_writes,
              check_system_attributes_and_hand_edit_overwrite, check_memberships_add_before_remove, check_system_note,
              check_links_append_only_and_refusal, check_status_transition_zone, check_lock, check_views_and_refresh,
              check_config_create_and_list]
```

`tests/conformance/test_fake.py`:
```python
import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tests.conformance import suite


def _make(caps=frozenset(Capability)):
    b = FakeBackend(capabilities=caps)
    b.setup(suite.SPEC)
    return b


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms(check):
    check(_make())


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_fake_conforms_without_multi_parent(check):
    check(_make(frozenset(Capability) - {Capability.MULTI_PARENT}))


def test_fake_persists_to_json(tmp_path):
    p = tmp_path / "fake.json"
    b = FakeBackend(path=p)
    b.setup(suite.SPEC)
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b2 = FakeBackend(path=p)
    b2.open()
    assert b2.find("song", suite.SONG.identity) is not None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_plan_ops.py tests/conformance -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `core/plan.py` (operations only)**

```python
"""The write plan (§4.2): an ordered list of zone-tagged operations over refs.

`build_plan()` (Task 19) turns a diff plus the backend's current records into
this list; a backend renders it. Every applied operation reports in the same
shape as `describe`, so the sync report is derived from the applied plan.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union

from tinkertune.core.records import Memberships, Ref


@dataclass(frozen=True)
class SystemChild:
    title: str
    content: str
    mime: str = "text/html"


@dataclass(frozen=True)
class Create:
    ref: Ref
    title: str
    body: str
    attributes: dict[str, Any]             # system AND owner attributes: creation is the only owner write
    memberships: Memberships
    children: tuple[SystemChild, ...] = ()


@dataclass(frozen=True)
class SetSystemAttributes:
    ref: Ref
    attributes: dict[str, Any]             # the complete desired system set; absent means "remove"
    hand_edits: tuple[tuple[str, Any, Any], ...] = ()


@dataclass(frozen=True)
class SetMemberships:
    ref: Ref
    memberships: Memberships


@dataclass(frozen=True)
class SetSystemNote:
    ref: Ref                               # the owner note (a song, or LIBRARY_REF for dashboard widgets)
    title: str
    content: str
    mime: str = "text/html"


@dataclass(frozen=True)
class SetStatus:
    """Zone `transition`: the only owner-attribute write after creation (§9.4)."""
    ref: Ref
    status: str
    actor: str
    extra: dict[str, Any] = field(default_factory=dict)   # statusNote, recheckAfter
    reason: str = ""


@dataclass(frozen=True)
class AppendLink:
    ref: Ref
    link: dict[str, Any]


@dataclass(frozen=True)
class RejectLink:
    ref: Ref
    url: str
    reason: str


@dataclass(frozen=True)
class SetView:
    name: str
    params: dict[str, Any] = field(default_factory=dict)


Op = Union[Create, SetSystemAttributes, SetMemberships, SetSystemNote, SetStatus, AppendLink, RejectLink, SetView]

ZONES = {Create: "creation", SetSystemAttributes: "system", SetMemberships: "system", SetSystemNote: "system note",
         SetStatus: "transition", AppendLink: "links", RejectLink: "links", SetView: "views"}

ACTIONS = ("created", "updated", "unchanged", "refused", "existing")


@dataclass(frozen=True)
class OpResult:
    op: Op
    action: str
    note_id: str | None = None
    detail: str = ""


PlanReport = list[OpResult]


def zone(op: Op) -> str:
    return ZONES[type(op)]


_VERB = {"created": "CREATE", "updated": "UPDATE", "unchanged": "KEEP", "refused": "REFUSE", "existing": "EXISTS"}


def _subject(op: Op) -> str:
    if isinstance(op, SetView):
        return f"view {op.name}"
    return f"{op.ref.type} {op.ref.identity}"


def _what(r: OpResult) -> str:
    op = r.op
    if isinstance(op, Create):
        return repr(op.title)
    if isinstance(op, SetSystemAttributes):
        s = r.detail or "attributes"
        if op.hand_edits:
            s += "  [hand edit: " + "; ".join(f"{k} {old!r} → {new!r}".replace("'", "") for k, old, new in op.hand_edits) + "]"
        return s
    if isinstance(op, SetMemberships):
        return "memberships" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, SetSystemNote):
        return f"{op.title!r}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, SetStatus):
        return f"status → {op.status} ({op.actor}: {op.reason})" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, AppendLink):
        return f"link {op.link.get('url')}" + (f"  {r.detail}" if r.detail else "")
    if isinstance(op, RejectLink):
        return f"reject {op.url}" + (f"  {r.detail}" if r.detail else "")
    return r.detail


def describe_line(r: OpResult) -> str:
    return f"{_VERB[r.action]:<8} {_subject(r.op)}  {_what(r)}".rstrip()


def summary(report: PlanReport) -> dict[str, int]:
    out = {a: 0 for a in ACTIONS}
    for r in report:
        out[r.action] += 1
    return out
```

- [ ] **Step 4: Implement `backends/interface.py`**

```python
"""The Storage Backend Interface (§4): the only way the command touches notes."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Protocol

from tinkertune.core.features import Capability
from tinkertune.core.plan import Create, Op, OpResult, PlanReport
from tinkertune.core.records import Record, Ref


@dataclass(frozen=True)
class Library:
    backend: str
    library_id: str
    title: str
    capabilities: frozenset[Capability]
    version: str | None
    roles: dict[str, str]          # tool-owned note role → backend note id (songs, albums, …, widget:burnDown, …)


@dataclass(frozen=True)
class LibrarySpec:
    title: str
    parent_id: str | None
    adapters: tuple[str, ...] = ("spotify", "mixxx")


@dataclass(frozen=True)
class LockInfo:
    holder: str
    expires_at: str                # ISO 8601 Z


@dataclass(frozen=True)
class LinksDoc:
    ok: bool
    links: list[dict[str, Any]]
    error: str | None = None


class PlanObserver(Protocol):
    def created(self, op: Create, note_id: str, children: dict[str, str]) -> None: ...
    def applied(self, result: OpResult) -> None: ...


# Roles every backend's setup() must register in Library.roles
REQUIRED_ROLES = ("config", "templates", "providers", "pairs", "tagMappings", "crateRules", "bindings",
                  "songs", "pipeline", "albums", "artists", "sourceContainers", "libraryContainers",
                  "widget:burnDown", "widget:nextUp", "widget:bundles", "widget:lastSync", "widget:validation", "widget:quickLinks")

SYSTEM_CHILD_TITLES = ("Sync details", "Links")


class StorageBackend(ABC):
    name: str = "abstract"

    @abstractmethod
    def open(self) -> Library: ...

    @abstractmethod
    def list(self, type_: str) -> list[Record]: ...

    @abstractmethod
    def find(self, type_: str, identity: str) -> Record | None: ...

    @abstractmethod
    def read_links(self, record: Record) -> LinksDoc: ...

    @abstractmethod
    def describe(self, plan: list[Op]) -> PlanReport: ...

    @abstractmethod
    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport: ...

    @abstractmethod
    def setup(self, spec: LibrarySpec) -> Library: ...

    @abstractmethod
    def refresh_views(self) -> list[str]: ...

    @abstractmethod
    def lock(self, holder: str, ttl_seconds: int) -> LockInfo: ...

    @abstractmethod
    def unlock(self, holder: str, force: bool = False) -> None: ...

    @abstractmethod
    def lock_status(self) -> LockInfo | None: ...

    @abstractmethod
    def create_config(self, type_: str, title: str, attributes: dict[str, Any], relations: dict[str, str]) -> str: ...
```

- [ ] **Step 5: Implement `backends/fake.py`**

The Fake stores notes the way Trilium does (a note with owned attributes, a set of parent ids, children, content) so the Trilium backend's mapping decisions are exercised in the same shape. Capabilities are switchable per instance.

```python
"""In-memory Storage Backend (§4.3): declares every capability, lets tests switch any off,
optionally persists to a JSON file so CLI tests can run commands as separate invocations."""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from tinkertune.backends.interface import (REQUIRED_ROLES, SYSTEM_CHILD_TITLES, Library, LibrarySpec, LinksDoc,
                                           LockInfo, PlanObserver, StorageBackend)
from tinkertune.core import values as V
from tinkertune.core.features import Capability
from tinkertune.core.plan import (AppendLink, Create, Op, OpResult, PlanReport, RejectLink, SetMemberships,
                                  SetStatus, SetSystemAttributes, SetSystemNote, SetView)
from tinkertune.core.records import LIBRARY_REF, Memberships, Record, Ref
from tinkertune.errors import LockedError

ROLE_TYPES = {"songs": "song", "albums": "album", "artists": "artist", "sourceContainers": "source_container",
              "libraryContainers": "library_container", "providers": "provider", "pairs": "pair", "tagMappings": "tag_mapping",
              "crateRules": "crate_rule", "bindings": "binding"}
TYPE_ROLES = {v: k for k, v in ROLE_TYPES.items()}
LINK_KEY_URL = "url"


@dataclass
class FakeNote:
    note_id: str
    title: str
    type: str = "text"
    mime: str = "text/html"
    content: str = ""
    labels: list[tuple[str, str, bool]] = field(default_factory=list)      # (name, value, inheritable)
    relations: list[tuple[str, str]] = field(default_factory=list)         # (name, target note id)
    parents: list[str] = field(default_factory=list)                        # branch order = creation order
    collapsed: bool = False

    def label_values(self, name: str) -> list[str]:
        return [v for n, v, _ in self.labels if n == name]

    def relation_targets(self, name: str) -> tuple[str, ...]:
        return tuple(t for n, t in self.relations if n == name)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeBackend(StorageBackend):
    name = "fake"

    def __init__(self, path: Path | None = None, capabilities: frozenset[Capability] = frozenset(Capability), version: str = "fake-1"):
        self.path = Path(path) if path else None
        self.caps = frozenset(capabilities)
        self.version = version
        self.notes: dict[str, FakeNote] = {}
        self.library_id: str | None = None
        self.roles: dict[str, str] = {}
        self.op_count = 0                      # for the timing test
        if self.path and self.path.exists():
            self._load()

    # ── persistence ──
    def _save(self) -> None:
        if not self.path:
            return
        data = {"library_id": self.library_id, "roles": self.roles, "caps": sorted(c.value for c in self.caps),
                "notes": {k: asdict(n) for k, n in self.notes.items()}}
        self.path.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")

    def _load(self) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.library_id, self.roles = data["library_id"], data["roles"]
        self.caps = frozenset(Capability(c) for c in data["caps"])
        self.notes = {k: FakeNote(**{**n, "labels": [tuple(x) for x in n["labels"]], "relations": [tuple(x) for x in n["relations"]]})
                      for k, n in data["notes"].items()}

    # ── primitives ──
    def _new(self, title: str, parent: str | None, type_: str = "text", mime: str = "text/html", content: str = "",
             collapsed: bool = False) -> FakeNote:
        n = FakeNote(uuid.uuid4().hex[:12], title, type_, mime, content, parents=[parent] if parent else [], collapsed=collapsed)
        self.notes[n.note_id] = n
        self.op_count += 1
        return n

    def _set_label(self, n: FakeNote, name: str, value: str) -> None:
        n.labels = [l for l in n.labels if l[0] != name] + [(name, value, False)]

    def _descendants(self, root: str) -> list[FakeNote]:
        out, stack = [], [root]
        while stack:
            pid = stack.pop()
            for n in self.notes.values():
                if pid in n.parents and n not in out:
                    out.append(n)
                    stack.append(n.note_id)
        return out

    def _of_type(self, type_: str) -> list[FakeNote]:
        tmpl = self.roles.get(f"template:{type_}")
        return [n for n in self._descendants(self.library_id) if tmpl in n.relation_targets("template")]

    def _child_by_title(self, parent: str, title: str) -> FakeNote | None:
        for n in self.notes.values():
            if parent in n.parents and n.title == title and n.label_values(V.SYSTEM_LABEL) != []:
                return n
        return None

    # ── interface: open / read ──
    def open(self) -> Library:
        if not self.library_id:
            raise RuntimeError("fake backend has no library; call setup()")
        return Library("fake", self.library_id, self.notes[self.library_id].title, self.caps, self.version, dict(self.roles))

    def _record(self, n: FakeNote, type_: str) -> Record:
        attrs: dict[str, Any] = {}
        for name in dict.fromkeys(l[0] for l in n.labels):
            d = V.attr_def(type_, name)
            if d is None:
                continue
            vals = n.label_values(name)
            attrs[name] = V.parse(d, vals if d.multi else vals[0])
        rel_names = V.RELATIONS[type_]
        rels = {name: n.relation_targets(name) for name in rel_names}
        mem = Memberships()
        if type_ in V.CONTENT_TYPES:
            def refs(name: str, t: str | tuple[str, ...]) -> tuple[Ref, ...]:
                out = []
                for tid in rels.get(name, ()):
                    tn = self.notes.get(tid)
                    if tn is None:
                        continue
                    for tt in ((t,) if isinstance(t, str) else t):
                        if self.roles.get(f"template:{tt}") in tn.relation_targets("template"):
                            out.append(Ref(tt, tn.label_values(V.IDENTITY_LABEL)[0]))
                return tuple(out)
            album = refs("album", "album")
            mem = Memberships(album=album[0] if album else None, artists=refs("artist", "artist"),
                              wanted_in=refs("wantedIn", "source_container"), playable_in=refs("playableIn", "library_container"),
                              paired=refs("pairedContainer", ("source_container", "library_container")) + refs("albumArtist", "artist"))
            if type_ == "album":
                mem = Memberships(artists=refs("albumArtist", "artist"))
        children = {c.title: c.note_id for c in self.notes.values() if n.note_id in c.parents and c.label_values(V.SYSTEM_LABEL)}
        return Record(type=type_, identity=attrs.get(V.IDENTITY_LABEL, n.title), note_id=n.note_id, title=n.title, attributes=attrs,
                      memberships=mem, relations={k: v for k, v in rels.items() if type_ in V.CONFIG_TYPES},
                      system_children=children, inheritable_labels=tuple(l[0] for l in n.labels if l[2]),
                      has_template=bool(n.relation_targets("template")))

    def list(self, type_: str) -> list[Record]:
        return sorted((self._record(n, type_) for n in self._of_type(type_)), key=lambda r: (r.identity, r.note_id))

    def find(self, type_: str, identity: str) -> Record | None:
        for n in self._of_type(type_):
            if n.label_values(V.IDENTITY_LABEL) == [identity]:
                return self._record(n, type_)
        return None

    def read_links(self, record: Record) -> LinksDoc:
        cid = record.system_children.get("Links")
        if cid is None:
            return LinksDoc(False, [], "no Links note")
        try:
            data = json.loads(self.notes[cid].content)
            return LinksDoc(True, list(data["links"]))
        except (ValueError, KeyError, TypeError) as exc:
            return LinksDoc(False, [], f"Links note does not parse as JSON: {exc}")

    # ── test hooks (every backend provides them for the conformance suite) ──
    def parents_of(self, note_id: str) -> set[str]:
        return set(self.notes[note_id].parents)

    def read_system_note(self, ref: Ref, title: str) -> str | None:
        owner = self._resolve(ref, {})
        c = self._child_by_title(owner, title) if owner else None
        return c.content if c else None

    def corrupt_links(self, ref: Ref) -> None:
        c = self._child_by_title(self._resolve(ref, {}), "Links")
        c.content = "{not json"
        self._save()

    # ── interface: write plan ──
    def _resolve(self, ref: Ref, known: dict[Ref, str]) -> str | None:
        if ref == LIBRARY_REF:
            return self.library_id
        if ref in known and known[ref] in self.notes:
            return known[ref]
        r = self.find(ref.type, ref.identity)
        return r.note_id if r else None

    def describe(self, plan: list[Op]) -> PlanReport:
        snapshot = (json.dumps({k: asdict(n) for k, n in self.notes.items()}, sort_keys=True), self.op_count)
        try:
            return self._run(plan, {}, None, dry=True)
        finally:
            self.notes = {k: FakeNote(**{**n, "labels": [tuple(x) for x in n["labels"]], "relations": [tuple(x) for x in n["relations"]]})
                          for k, n in json.loads(snapshot[0]).items()}
            self.op_count = snapshot[1]

    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport:
        try:
            return self._run(plan, dict(known), observer, dry=False)
        finally:
            self._save()

    def _run(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None, dry: bool) -> PlanReport:
        report: PlanReport = []
        for op in plan:
            if isinstance(op, Create):
                r = self._create(op, known)
                if r.action == "created":
                    known[op.ref] = r.note_id
                    if observer and not dry:
                        observer.created(op, r.note_id, {c.title: c.note_id for c in self.notes.values()
                                                         if r.note_id in c.parents and c.label_values(V.SYSTEM_LABEL)})
            elif isinstance(op, SetSystemAttributes):
                r = self._set_attributes(op, known, zone=V.Zone.SYSTEM)
            elif isinstance(op, SetMemberships):
                r = self._set_memberships(op, known)
            elif isinstance(op, SetSystemNote):
                r = self._set_system_note(op, known)
            elif isinstance(op, SetStatus):
                r = self._set_status(op, known)
            elif isinstance(op, AppendLink):
                r = self._append_link(op, known)
            elif isinstance(op, RejectLink):
                r = self._reject_link(op, known)
            elif isinstance(op, SetView):
                r = OpResult(op, "unchanged", None, "fake has no views")
            else:  # pragma: no cover
                raise TypeError(op)
            report.append(r)
            if observer and not dry:
                observer.applied(r)
        return report

    def _write_attrs(self, n: FakeNote, type_: str, attrs: dict[str, Any], zone: V.Zone | None) -> list[str]:
        """Rewrite the labels of `zone` (None = both) to exactly `attrs`; return changed names."""
        desired = V.canonical_attributes(type_, {k: v for k, v in attrs.items() if zone is None or V.attr_def(type_, k).zone is zone})
        changed = []
        names = {l[0] for l in n.labels if (d := V.attr_def(type_, l[0])) and (zone is None or d.zone is zone)} | set(desired)
        for name in sorted(names):
            d = V.attr_def(type_, name)
            want = desired.get(name)
            want_list = want if isinstance(want, list) else ([want] if want is not None else [])
            if n.label_values(name) != want_list:
                changed.append(name)
                n.labels = [l for l in n.labels if l[0] != name] + [(name, v, False) for v in want_list]
                self.op_count += 1
        return changed

    def _create(self, op: Create, known: dict[Ref, str]) -> OpResult:
        existing = self.find(op.ref.type, op.ref.identity)
        if existing:
            return OpResult(op, "existing", existing.note_id, "find() returned a note; nothing created")
        home = self.roles[TYPE_ROLES[op.ref.type]]
        n = self._new(op.title, home, content=op.body)
        n.relations.append(("template", self.roles[f"template:{op.ref.type}"]))
        self._write_attrs(n, op.ref.type, {**op.attributes, V.IDENTITY_LABEL: op.ref.identity}, None)
        for child in op.children:
            c = self._new(child.title, n.note_id, "code" if child.mime == "application/json" else "text", child.mime, child.content)
            self._set_label(c, V.SYSTEM_LABEL, "")
            self._set_label(c, "archived", "")
        known[op.ref] = n.note_id
        self._render_memberships(n, op.ref.type, op.memberships, known)
        return OpResult(op, "created", n.note_id, "")

    def _set_attributes(self, op: SetSystemAttributes, known: dict[Ref, str], zone: V.Zone) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        changed = self._write_attrs(self.notes[nid], op.ref.type, op.attributes, zone)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _render_memberships(self, n: FakeNote, type_: str, m: Memberships, known: dict[Ref, str]) -> list[str]:
        changed: list[str] = []
        home = self.roles[TYPE_ROLES[type_]]
        by_rel = m.by_relation()
        if type_ == "album":
            by_rel = {"albumArtist": m.artists}
        for rel, refs in by_rel.items():
            if rel not in V.RELATIONS[type_]:
                continue
            want = tuple(t for t in (self._resolve(r, known) for r in refs) if t)
            if n.relation_targets(rel) != want:
                changed.append(rel)
                n.relations = [x for x in n.relations if x[0] != rel] + [(rel, t) for t in want]
                self.op_count += 1
        if Capability.MULTI_PARENT in self.caps and type_ == "song":
            want_parents = [home] + [t for rel in ("album", "artist", "wantedIn", "playableIn") for t in n.relation_targets(rel)]
            for p in want_parents:                          # additions first
                if p not in n.parents:
                    n.parents.append(p)
                    changed.append("branch+")
                    self.op_count += 1
            for p in list(n.parents):                       # then removals; the home branch is never removed
                if p not in want_parents and p != home:
                    if len(n.parents) == 1:
                        raise RuntimeError("refusing to remove the last branch")
                    n.parents.remove(p)
                    changed.append("branch-")
                    self.op_count += 1
        return changed

    def _set_memberships(self, op: SetMemberships, known: dict[Ref, str]) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        changed = self._render_memberships(self.notes[nid], op.ref.type, op.memberships, known)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(dict.fromkeys(changed)))

    def _set_system_note(self, op: SetSystemNote, known: dict[Ref, str]) -> OpResult:
        owner = self._resolve(op.ref, known)
        if owner is None:
            return OpResult(op, "refused", None, f"no owner note for {op.ref}")
        c = self._child_by_title(owner, op.title)
        if c is None:
            c = self._new(op.title, owner, "code" if op.mime == "application/json" else "text", op.mime, op.content)
            self._set_label(c, V.SYSTEM_LABEL, "")
            if op.ref != LIBRARY_REF:
                self._set_label(c, "archived", "")
            return OpResult(op, "created", c.note_id, "")
        if c.content == op.content:
            return OpResult(op, "unchanged", c.note_id, "")
        c.content = op.content
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, "")

    def _set_status(self, op: SetStatus, known: dict[Ref, str]) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        n = self.notes[nid]
        attrs = {"status": op.status, **op.extra}
        changed = []
        for k, v in V.canonical_attributes(op.ref.type, attrs).items():
            if n.label_values(k) != [v]:
                self._set_label(n, k, v)
                changed.append(k)
                self.op_count += 1
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _links_note(self, ref: Ref, known: dict[Ref, str]) -> tuple[FakeNote | None, dict | None, str]:
        owner = self._resolve(ref, known)
        if owner is None:
            return None, None, f"no {ref.type} with identity {ref.identity}"
        c = self._child_by_title(owner, "Links")
        if c is None:
            return None, None, "no Links note"
        try:
            data = json.loads(c.content)
            data["links"]
        except (ValueError, KeyError, TypeError) as exc:
            return c, None, f"Links note does not parse as JSON ({exc}); refusing to overwrite it"
        return c, data, ""

    def _append_link(self, op: AppendLink, known: dict[Ref, str]) -> OpResult:
        from tinkertune.core.links import normalize_url
        c, data, err = self._links_note(op.ref, known)
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        key = normalize_url(op.link["url"])
        if any(normalize_url(l.get("url", "")) == key for l in data["links"]):
            return OpResult(op, "unchanged", c.note_id, "already recorded")
        data["links"].append(dict(op.link))
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, "")

    def _reject_link(self, op: RejectLink, known: dict[Ref, str]) -> OpResult:
        from tinkertune.core.links import normalize_url
        c, data, err = self._links_note(op.ref, known)
        if data is None:
            return OpResult(op, "refused", c.note_id if c else None, err)
        key = normalize_url(op.url)
        hits = [l for l in data["links"] if normalize_url(l.get("url", "")) == key]
        if not hits:
            return OpResult(op, "refused", c.note_id, f"no link with url {op.url}")
        if all(l.get("status") == "rejected" and l.get("rejected_reason") == op.reason for l in hits):
            return OpResult(op, "unchanged", c.note_id, "already rejected")
        for l in hits:
            l["status"], l["rejected_reason"] = "rejected", op.reason
        c.content = json.dumps(data, indent=2, ensure_ascii=False)
        self.op_count += 1
        return OpResult(op, "updated", c.note_id, "")

    # ── interface: setup / views / lock / config ──
    def setup(self, spec: LibrarySpec) -> Library:
        lib = self._new(spec.title, spec.parent_id)
        self.library_id = lib.note_id
        self._set_label(lib, "tinkertuneLibrary", "")
        self._set_label(lib, "viewType", "dashboard")
        cfg = self._new("TINKERTUNE", lib.note_id)
        self.roles["config"] = cfg.note_id
        tmpl = self._new("Templates", cfg.note_id)
        self.roles["templates"] = tmpl.note_id
        for t in V.CONTENT_TYPES + V.CONFIG_TYPES:
            n = self._new(t.replace("_", " ").title(), tmpl.note_id)
            self._set_label(n, "template", "")
            self._set_label(n, V.TYPE_LABEL, t)
            self.roles[f"template:{t}"] = n.note_id
        for role, title in (("providers", "Providers"), ("pairs", "Pairs"), ("tagMappings", "Tag Mappings"),
                            ("crateRules", "Crate Rules"), ("bindings", "Bindings")):
            n = self._new(title, cfg.note_id)
            self._set_label(n, "viewType", "table")
            self.roles[role] = n.note_id
        for role, title in (("songs", "Songs"), ("albums", "Albums"), ("artists", "Artists"),
                            ("sourceContainers", "Source Containers"), ("libraryContainers", "Library Containers")):
            n = self._new(title, lib.note_id, collapsed=True)
            self._set_label(n, "viewType", "table")
            self.roles[role] = n.note_id
        p = self._new("Pipeline", lib.note_id, type_="search")
        self._set_label(p, "searchString", f"#{V.TYPE_LABEL}=song")
        self._set_label(p, "viewType", "board")
        self._set_label(p, "board:groupBy", "status")
        self.roles["pipeline"] = p.note_id
        for role, title in (("widget:burnDown", "Burn-down"), ("widget:nextUp", "Next up"), ("widget:bundles", "Bundles")):
            n = self._new(title, lib.note_id, type_="render")
            self._set_label(n, V.SYSTEM_LABEL, "")
            self.roles[role] = n.note_id
        for role, title in (("widget:lastSync", "Last sync"), ("widget:validation", "Validation findings"), ("widget:quickLinks", "Quick links")):
            n = self._new(title, lib.note_id, content="<p>not yet</p>")
            self._set_label(n, V.SYSTEM_LABEL, "")
            self.roles[role] = n.note_id
        for role in REQUIRED_ROLES:
            assert role in self.roles, role
        self._save()
        return self.open()

    def refresh_views(self) -> list[str]:
        touched = []
        for role, want in (("songs", "table"), ("albums", "table"), ("artists", "table"), ("pipeline", "board")):
            n = self.notes[self.roles[role]]
            if n.label_values("viewType") != [want]:
                self._set_label(n, "viewType", want)
                touched.append(role)
        self._save()
        return touched

    def _lock_label(self) -> LockInfo | None:
        vals = self.notes[self.library_id].label_values("tinkertuneLock")
        if not vals:
            return None
        holder, _, exp = vals[0].partition("|")
        return LockInfo(holder, exp)

    def lock(self, holder: str, ttl_seconds: int) -> LockInfo:
        cur = self._lock_label()
        if cur and cur.holder != holder and cur.expires_at > _iso(_now()):
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; `tinkertune unlock --force` clears a stale lock")
        info = LockInfo(holder, _iso(_now() + timedelta(seconds=ttl_seconds)))
        self._set_label(self.notes[self.library_id], "tinkertuneLock", f"{info.holder}|{info.expires_at}")
        self._save()
        return info

    def unlock(self, holder: str, force: bool = False) -> None:
        cur = self._lock_label()
        if cur is None:
            return
        if cur.holder != holder and not force:
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}")
        n = self.notes[self.library_id]
        n.labels = [l for l in n.labels if l[0] != "tinkertuneLock"]
        self._save()

    def lock_status(self) -> LockInfo | None:
        return self._lock_label()

    def create_config(self, type_: str, title: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        n = self._new(title, self.roles[TYPE_ROLES[type_]])
        n.relations.append(("template", self.roles[f"template:{type_}"]))
        self._write_attrs(n, type_, attributes, None)
        for rel, target in relations.items():
            n.relations.append((rel, target))
        self._save()
        return n.note_id
```

`_append_link` imports `core/links.py`, which is ported in Task 16. Port it **now**: copy `~/src/tunetracker/bin/lib/links.py` to `src/tinkertune/core/links.py` unchanged, and `~/src/tunetracker/tests/test_links.py` to `tests/test_links.py` with the import rewritten to `from tinkertune.core.links import …` (drop any test that touches a vault path; keep `normalize_url`, `is_direct_file_url`, `classify`, `validate_link`, `merge_links` tests).

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_plan_ops.py tests/conformance tests/test_links.py -v`
Expected: PASS (2 + 2×11 + 1 + the links tests).

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/core/plan.py src/tinkertune/core/links.py src/tinkertune/backends tests/test_plan_ops.py tests/test_links.py tests/conformance
git commit -m "feat(backends): write-plan operations, Storage Backend Interface, Fake backend and conformance suite

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 5: Library marker and backend selection (§3)

**Files:**
- Create: `src/tinkertune/config/__init__.py`, `src/tinkertune/config/marker.py`, `src/tinkertune/config/selection.py`, `src/tinkertune/state/__init__.py`, `src/tinkertune/state/paths.py`
- Test: `tests/test_marker.py`, `tests/test_selection.py`

**Interfaces:**
- Produces: `Marker` dataclass + `find_marker(cwd) -> Path | None`, `read_marker(path) -> Marker`, `write_marker(path, marker, body="")`; `Selection` dataclass + `select(flags, cwd, env, probe, writing) -> Selection`; `DEFAULT_ETAPI_URL = "http://localhost:8080/etapi"`, `DEFAULT_TOKEN_FILE = ~/.config/tinkertune/etapi-token`; `StatePaths(root)`.
- `probe(url: str, token: str) -> list[tuple[str, str]]` returns `(noteId, title)` candidates carrying `#tinkertuneLibrary`, or raises `BackendUnreachable`. The CLI supplies the real one (Task 9); tests supply fakes.

- [ ] **Step 1: Write the failing tests**

`tests/test_marker.py`:
```python
from pathlib import Path
import pytest
from tinkertune.config.marker import Marker, find_marker, read_marker, write_marker
from tinkertune.errors import UsageError


def test_round_trip(tmp_path):
    m = Marker(backend="trilium", library="abc123", etapi_url="http://127.0.0.1:37840/etapi",
               etapi_token_file="~/.config/tinkertune/etapi-token", trilium_version="0.106.0")
    p = tmp_path / "TINKERTUNE.md"
    write_marker(p, m, body="# My library\n\nThe World Bass pair is the one that matters.\n")
    text = p.read_text()
    assert text.startswith("---\nbackend: trilium\n") and "etapi_token_file: ~/.config/tinkertune/etapi-token" in text
    assert "The World Bass pair" in text
    assert read_marker(p) == m
    # the body is the owner's: a rewrite keeps it
    write_marker(p, Marker(backend="trilium", library="abc123", etapi_url="u", etapi_token_file="f", trilium_version="0.106.1"))
    assert "The World Bass pair" in p.read_text() and read_marker(p).trilium_version == "0.106.1"


def test_find_marker_walks_up(tmp_path):
    (tmp_path / "TINKERTUNE.md").write_text("---\nbackend: trilium\nlibrary: x\n---\n")
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    assert find_marker(sub) == tmp_path / "TINKERTUNE.md"
    assert find_marker(tmp_path.parent) is None or find_marker(tmp_path.parent) != tmp_path / "TINKERTUNE.md"


def test_bad_marker(tmp_path):
    p = tmp_path / "TINKERTUNE.md"
    p.write_text("---\nbackend: notion\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)
    p.write_text("no frontmatter at all\n")
    with pytest.raises(UsageError):
        read_marker(p)


def test_fake_marker(tmp_path):
    p = tmp_path / "TINKERTUNE.md"
    p.write_text("---\nbackend: fake\nfake_state: state/fake.json\nfake_capabilities:\n  - multi_parent\n---\n")
    m = read_marker(p)
    assert m.backend == "fake" and m.fake_state == "state/fake.json" and m.fake_capabilities == ("multi_parent",)
```

`tests/test_selection.py` (every branch of §3):
```python
from pathlib import Path
import pytest
from tinkertune.config.selection import DEFAULT_ETAPI_URL, Flags, select
from tinkertune.errors import BackendUnreachable, CapabilityUnsupported, NoLibraryError, UsageError


def _marker(tmp_path, text="---\nbackend: trilium\nlibrary: lib1\netapi_url: http://x/etapi\netapi_token_file: tok\n---\n"):
    (tmp_path / "TINKERTUNE.md").write_text(text)


def _probe_with(cands):
    def probe(url, token):
        assert url == DEFAULT_ETAPI_URL
        return cands
    return probe


def test_both_flags_is_an_error(tmp_path):
    with pytest.raises(UsageError):
        select(Flags(trilium=True, obsidian=True), tmp_path, {}, _probe_with([]), writing=False)


def test_obsidian_flag_stops_and_asks(tmp_path):
    with pytest.raises(CapabilityUnsupported):
        select(Flags(obsidian=True), tmp_path, {}, _probe_with([]), writing=False)


def test_step_2_marker_wins_over_probe(tmp_path):
    _marker(tmp_path)
    s = select(Flags(), tmp_path, {}, _probe_with([("other", "Other")]), writing=True)
    assert s.step == 2 and s.backend == "trilium" and s.library_id == "lib1" and s.etapi_url == "http://x/etapi"
    assert s.root == tmp_path


def test_step_1_trilium_flag_still_needs_a_library(tmp_path):
    _marker(tmp_path)
    s = select(Flags(trilium=True), tmp_path, {}, _probe_with([]), writing=True)
    assert s.step == 1 and s.library_id == "lib1"


def test_step_3_single_candidate_for_read_only(tmp_path):
    env = {"TINKERTUNE_ETAPI_TOKEN": "t"}
    s = select(Flags(), tmp_path, env, _probe_with([("lib9", "Lib Nine")]), writing=False)
    assert s.step == 3 and s.library_id == "lib9" and s.root is None and s.etapi_url == DEFAULT_ETAPI_URL


def test_step_3_several_candidates_lists_them(tmp_path):
    env = {"TINKERTUNE_ETAPI_TOKEN": "t"}
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, env, _probe_with([("a", "Lib A"), ("b", "Lib B")]), writing=False)
    assert e.value.choices == ("a: Lib A", "b: Lib B")


def test_step_3_token_file_fallback(tmp_path, monkeypatch):
    tok = tmp_path / "etapi-token"
    tok.write_text("secret\n")
    monkeypatch.setattr("tinkertune.config.selection.DEFAULT_TOKEN_FILE", tok)
    seen = {}
    def probe(url, token):
        seen["token"] = token
        return [("lib9", "L")]
    select(Flags(), tmp_path, {}, probe, writing=False)
    assert seen["token"] == "secret"


def test_writing_command_without_marker_exits_3_with_exact_message(tmp_path):
    env = {"TINKERTUNE_ETAPI_TOKEN": "t"}
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, env, _probe_with([("lib9", "L")]), writing=True)
    assert str(e.value) == "no TINKERTUNE.md here; run `tinkertune setup --write-marker <noteId>`"


def test_step_4_nothing(tmp_path):
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, {}, _probe_with([]), writing=False)
    assert "set up Trilium" in str(e.value) and "Obsidian" in str(e.value)


def test_step_3_unreachable_is_nothing_not_exit_6(tmp_path):
    def probe(url, token):
        raise BackendUnreachable("down")
    with pytest.raises(NoLibraryError):
        select(Flags(), tmp_path, {"TINKERTUNE_ETAPI_TOKEN": "t"}, probe, writing=False)


def test_setup_counts_as_read_only_for_selection(tmp_path):
    s = select(Flags(), tmp_path, {"TINKERTUNE_ETAPI_TOKEN": "t"}, _probe_with([("lib9", "L")]), writing=False, allow_none=True)
    assert s.step == 3
    s = select(Flags(), tmp_path, {}, _probe_with([]), writing=False, allow_none=True)
    assert s.step == 4 and s.backend is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_marker.py tests/test_selection.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

`src/tinkertune/config/__init__.py`, `src/tinkertune/state/__init__.py`: empty.

`src/tinkertune/config/marker.py`:
```python
"""TINKERTUNE.md — the local library marker (§3). Frontmatter is the tool's; the body is the owner's."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from tinkertune.errors import UsageError

MARKER_NAME = "TINKERTUNE.md"
BACKENDS = ("trilium", "obsidian", "fake")
_FM = re.compile(r"\A---\n(.*?)\n---\n?(.*)\Z", re.DOTALL)


@dataclass(frozen=True)
class Marker:
    backend: str
    library: str | None = None               # Trilium library note id
    etapi_url: str | None = None
    etapi_token_file: str | None = None      # a path, never the token
    trilium_version: str | None = None
    vault: str | None = None                 # Obsidian
    fake_state: str | None = None            # Fake (tests only): JSON file relative to the marker
    fake_capabilities: tuple[str, ...] | None = None

    def frontmatter(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if v is not None}
        if "fake_capabilities" in d:
            d["fake_capabilities"] = list(d["fake_capabilities"])
        return d


def find_marker(cwd: Path) -> Path | None:
    for d in [cwd, *cwd.parents]:
        p = d / MARKER_NAME
        if p.is_file():
            return p
    return None


def read_marker(path: Path) -> Marker:
    m = _FM.match(path.read_text(encoding="utf-8"))
    if not m:
        raise UsageError(f"{path}: no frontmatter; TINKERTUNE.md must start with a --- block naming `backend`")
    try:
        data = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        raise UsageError(f"{path}: frontmatter is not valid YAML: {exc}") from exc
    backend = data.get("backend")
    if backend not in BACKENDS:
        raise UsageError(f"{path}: backend must be one of {', '.join(BACKENDS)}, got {backend!r}")
    caps = data.get("fake_capabilities")
    return Marker(
        backend=backend, library=_s(data.get("library")), etapi_url=_s(data.get("etapi_url")),
        etapi_token_file=_s(data.get("etapi_token_file")), trilium_version=_s(data.get("trilium_version")),
        vault=_s(data.get("vault")), fake_state=_s(data.get("fake_state")),
        fake_capabilities=tuple(str(c) for c in caps) if caps is not None else None,
    )


def _s(v) -> str | None:
    return None if v is None else str(v)


def write_marker(path: Path, marker: Marker, body: str | None = None) -> None:
    """Write the frontmatter; keep the existing body unless `body` is given."""
    existing_body = ""
    if path.exists():
        m = _FM.match(path.read_text(encoding="utf-8"))
        existing_body = m.group(2) if m else path.read_text(encoding="utf-8")
    if body is None:
        body = existing_body
    fm = yaml.safe_dump(marker.frontmatter(), sort_keys=False, default_flow_style=False, allow_unicode=True)
    path.write_text(f"---\n{fm}---\n{body}", encoding="utf-8")
```

`src/tinkertune/config/selection.py`:
```python
"""Backend selection, §3: flags → marker → default Trilium probe → nothing. First match wins."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from tinkertune.config.marker import Marker, find_marker, read_marker
from tinkertune.errors import BackendUnreachable, CapabilityUnsupported, NoLibraryError, UsageError

DEFAULT_ETAPI_URL = "http://localhost:8080/etapi"
DEFAULT_TOKEN_FILE = Path("~/.config/tinkertune/etapi-token").expanduser()
TOKEN_ENV = "TINKERTUNE_ETAPI_TOKEN"
NO_MARKER_MESSAGE = "no TINKERTUNE.md here; run `tinkertune setup --write-marker <noteId>`"

Probe = Callable[[str, str], list[tuple[str, str]]]


@dataclass(frozen=True)
class Flags:
    trilium: bool = False
    obsidian: bool = False


@dataclass(frozen=True)
class Selection:
    step: int                      # 1..4
    backend: str | None            # trilium | fake | None (step 4 with allow_none)
    root: Path | None              # directory holding TINKERTUNE.md, None at step 3/4
    marker: Marker | None
    library_id: str | None
    etapi_url: str | None
    etapi_token_file: str | None   # path; None when the token came from the environment
    etapi_token: str | None        # only set at step 3 (from env or default file)


def default_token(env: Mapping[str, str]) -> str | None:
    if env.get(TOKEN_ENV):
        return env[TOKEN_ENV].strip()
    if DEFAULT_TOKEN_FILE.is_file():
        return DEFAULT_TOKEN_FILE.read_text(encoding="utf-8").strip() or None
    return None


def select(flags: Flags, cwd: Path, env: Mapping[str, str], probe: Probe, writing: bool, allow_none: bool = False) -> Selection:
    if flags.trilium and flags.obsidian:
        raise UsageError("--trilium and --obsidian are mutually exclusive")
    if flags.obsidian:
        raise CapabilityUnsupported("backend.obsidian", "obsidian backend (deferred to a later cycle)")
    step = 1 if flags.trilium else 2
    marker_path = find_marker(cwd)
    if marker_path is not None:
        m = read_marker(marker_path)
        if flags.trilium and m.backend not in ("trilium", "fake"):
            raise UsageError(f"--trilium given but {marker_path} names backend {m.backend!r}")
        return Selection(step, m.backend, marker_path.parent, m, m.library, m.etapi_url, m.etapi_token_file, None)
    # step 3: the default Trilium
    token = default_token(env)
    candidates: list[tuple[str, str]] = []
    if token:
        try:
            candidates = probe(DEFAULT_ETAPI_URL, token)
        except BackendUnreachable:
            candidates = []
    if candidates:
        if writing:
            raise NoLibraryError(NO_MARKER_MESSAGE)
        if len(candidates) > 1:
            raise NoLibraryError("several TinkerTune libraries are labelled #tinkertuneLibrary; pass one with `setup --write-marker`:",
                                 choices=tuple(f"{nid}: {title}" for nid, title in candidates))
        nid, _ = candidates[0]
        return Selection(3, "trilium", None, None, nid, DEFAULT_ETAPI_URL, str(DEFAULT_TOKEN_FILE) if not env.get(TOKEN_ENV) else None, token)
    if allow_none:
        return Selection(4, None, None, None, None, None, None, token)
    if writing and token:
        raise NoLibraryError(NO_MARKER_MESSAGE)
    raise NoLibraryError("no TinkerTune library found: no TINKERTUNE.md here and no #tinkertuneLibrary note reachable at "
                         f"{DEFAULT_ETAPI_URL}; set up Trilium or an Obsidian vault with `tinkertune setup`",
                         choices=("set up Trilium", "set up an Obsidian vault"))
```

`src/tinkertune/state/paths.py`:
```python
"""Every local path the command uses (§8), next to TINKERTUNE.md."""
from __future__ import annotations

from pathlib import Path


class StatePaths:
    def __init__(self, root: Path):
        self.root = Path(root)

    @property
    def marker_path(self) -> Path: return self.root / "TINKERTUNE.md"
    @property
    def state_dir(self) -> Path: return self.root / "state"
    @property
    def reports_dir(self) -> Path: return self.root / "reports"
    @property
    def index_path(self) -> Path: return self.state_dir / "index.json"
    @property
    def leases_path(self) -> Path: return self.state_dir / "leases.json"
    @property
    def lock_path(self) -> Path: return self.state_dir / ".lock"

    def provider_dir(self, provider: str) -> Path: return self.state_dir / "providers" / provider
    def snapshot_path(self, provider: str, noun: str, container_id: str) -> Path:
        safe = container_id.replace("/", "_").replace("*", "all")
        return self.provider_dir(provider) / "snapshots" / f"{noun}-{safe}.json"
    def signals_dir(self, provider: str) -> Path: return self.provider_dir(provider) / "signals"
    def signal_path(self, provider: str, name: str) -> Path: return self.signals_dir(provider) / f"{name}.json"
    def diff_path(self, pair_id: str) -> Path: return self.state_dir / "pairs" / pair_id / "diff.json"
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_marker.py tests/test_selection.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/config src/tinkertune/state tests/test_marker.py tests/test_selection.py
git commit -m "feat(config): TINKERTUNE.md marker, backend selection order and state paths

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 6: Typed configuration records from the configuration notes (§6.2)

**Files:**
- Create: `src/tinkertune/config/records.py`
- Test: `tests/test_config_records.py`

**Interfaces:**
- Produces: everything under `config/records.py` in *Shared interfaces*. `load_config()` never raises for a bad note: it records the problem in `LibraryConfig.problems` (validate reports them; commands that need a pair raise `UsageError` through `resolve_pair`).

- [ ] **Step 1: Write the failing tests**

`tests/test_config_records.py`:
```python
import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.config.records import load_config, resolve_pair, wanted_containers
from tinkertune.core.plan import Create
from tinkertune.core.records import Memberships, Ref
from tinkertune.errors import UsageError


@pytest.fixture
def backend():
    b = FakeBackend()
    b.setup(LibrarySpec("L", None))
    b.open()
    sp = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"], "nouns": ["playlist"],
                                                "credentialFile": "~/.spotify.json"}, {})
    mx = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                              "nouns": ["crate", "playlist", "library"], "libraryRoot": "/music", "beetsConfig": "~/.config/beets/config.yaml"}, {})
    b.create_config("pair", "world-bass", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl1",
                                           "libraryNoun": "crate", "libraryContainerId": "1", "note": "look-alike: 'World Bass (old)'"},
                    {"sourceProvider": sp, "libraryProvider": mx})
    b.create_config("pair", "disabled", {"pairId": "disabled", "enabled": False, "sourceNoun": "playlist", "sourceContainerId": "pl0",
                                         "libraryNoun": "library", "libraryContainerId": "*"}, {"sourceProvider": sp, "libraryProvider": mx})
    return b


def test_providers_and_pairs(backend):
    cfg = load_config(backend)
    assert set(cfg.providers) == {"spotify", "mixxx"}
    assert cfg.providers["spotify"].rate_limit_per_minute == 30, "default from §7.3"
    assert cfg.providers["mixxx"].mixxxlib_path == "mixxxlib" and cfg.providers["mixxx"].library_root == "/music"
    p = cfg.pairs["world-bass"]
    assert p.enabled and p.source.provider.name == "spotify" and p.source.noun == "playlist" and p.source.container_id == "pl1"
    assert p.library.provider.name == "mixxx" and p.library.container_id == "1"
    assert cfg.problems == []
    assert resolve_pair(cfg, None).pair_id == "world-bass"
    assert resolve_pair(cfg, "disabled").pair_id == "disabled"
    with pytest.raises(UsageError):
        resolve_pair(cfg, "nope")


def test_two_enabled_pairs_need_an_explicit_id(backend):
    cfg = load_config(backend)
    sp = cfg.providers["spotify"].note_id
    mx = cfg.providers["mixxx"].note_id
    backend.create_config("pair", "second", {"pairId": "second", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "pl2",
                                             "libraryNoun": "library", "libraryContainerId": "*"}, {"sourceProvider": sp, "libraryProvider": mx})
    cfg = load_config(backend)
    with pytest.raises(UsageError):
        resolve_pair(cfg, None)


def test_bad_pair_is_a_problem_not_a_crash(backend):
    backend.create_config("pair", "broken", {"pairId": "broken", "enabled": True, "sourceNoun": "playlist", "sourceContainerId": "x",
                                             "libraryNoun": "crate", "libraryContainerId": "1"}, {})
    cfg = load_config(backend)
    assert "broken" not in cfg.pairs and any("broken" in p for p in cfg.problems)


def test_tag_mappings_and_wanted_containers(backend):
    cfg = load_config(backend)
    pair = cfg.pairs["world-bass"]
    white = Ref("source_container", "spotify:white")
    backend.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    wnote = backend.find("source_container", white.identity).note_id
    backend.create_config("tag_mapping", "white → color/white", {"tagValue": "color/white", "enabled": True},
                          {"container": wnote, "pair": pair.note_id})
    backend.create_config("tag_mapping", "blue (disabled)", {"tagValue": "color/blue", "enabled": False}, {"container": wnote})
    cfg = load_config(backend)
    assert len(cfg.tag_mappings) == 2
    wc = wanted_containers(cfg, pair, backend.list("source_container"))
    assert [(w.ref.container_id, w.is_pair_source, w.tag_values) for w in wc] == [("pl1", True, ()), ("white", False, ("color/white",))]


def test_tag_mapping_pair_defaults_to_the_only_enabled_pair(backend):
    cfg = load_config(backend)
    assert cfg.tag_mappings == []
    white = Ref("source_container", "spotify:white")
    backend.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source",
                                                   "containerNoun": "playlist", "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    wnote = backend.find("source_container", white.identity).note_id
    backend.create_config("tag_mapping", "white", {"tagValue": "color/white", "enabled": True}, {"container": wnote})
    cfg = load_config(backend)
    assert cfg.tag_mappings[0].pair_note_id is None
    wc = wanted_containers(cfg, cfg.pairs["world-bass"], backend.list("source_container"))
    assert any(w.ref.container_id == "white" for w in wc)


def test_bindings(backend):
    backend.create_config("binding", "majesty", {"kind": "match", "sourceItemId": "5smz", "libraryItemId": ["700", "701"]}, {})
    backend.create_config("binding", "not hustle", {"kind": "notMatch", "sourceItemId": "isrc:XX", "libraryItemId": ["880"]}, {})
    cfg = load_config(backend)
    assert [(b.kind, b.source_item_id, b.library_item_ids) for b in cfg.bindings] == [("match", "5smz", ("700", "701")), ("notMatch", "isrc:XX", ("880",))]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_config_records.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `config/records.py`**

```python
"""Typed configuration read from the five configuration note types (§6.2) through the interface."""
from __future__ import annotations

from dataclasses import dataclass, field

from tinkertune.backends.interface import StorageBackend
from tinkertune.core.records import Record
from tinkertune.errors import UsageError

DEFAULT_RATE_LIMIT = 30
DEFAULT_MIXXXLIB_PATH = "mixxxlib"
ROLES = ("source", "library")


@dataclass(frozen=True)
class ProviderConfig:
    note_id: str
    name: str
    adapter: str
    roles: tuple[str, ...]
    nouns: tuple[str, ...]
    credential_file: str | None = None
    rate_limit_per_minute: int | None = None
    mixxxlib_path: str = DEFAULT_MIXXXLIB_PATH
    settings_path: str | None = None
    library_root: str | None = None
    beets_config: str | None = None


@dataclass(frozen=True)
class ContainerRef:
    provider: ProviderConfig
    noun: str
    container_id: str


@dataclass(frozen=True)
class PairConfig:
    note_id: str
    pair_id: str
    enabled: bool
    source: ContainerRef
    library: ContainerRef
    note: str = ""


@dataclass(frozen=True)
class TagMappingConfig:
    note_id: str
    container_note_id: str
    tag_value: str
    enabled: bool
    pair_note_id: str | None


@dataclass(frozen=True)
class BindingConfig:
    note_id: str
    kind: str                      # match | notMatch
    source_item_id: str            # a provider track id or "isrc:<ISRC>"
    library_item_ids: tuple[str, ...]
    song_note_id: str | None = None
    note: str = ""


@dataclass(frozen=True)
class WantedContainer:
    ref: ContainerRef
    pair: PairConfig
    tag_values: tuple[str, ...]
    is_pair_source: bool


@dataclass
class LibraryConfig:
    providers: dict[str, ProviderConfig] = field(default_factory=dict)       # by providerName
    providers_by_note: dict[str, ProviderConfig] = field(default_factory=dict)
    pairs: dict[str, PairConfig] = field(default_factory=dict)
    tag_mappings: list[TagMappingConfig] = field(default_factory=list)
    crate_rules: list[Record] = field(default_factory=list)
    bindings: list[BindingConfig] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def enabled_pairs(self) -> list[PairConfig]:
        return [p for p in self.pairs.values() if p.enabled]


def _provider(r: Record) -> ProviderConfig:
    a = r.attributes
    name = a.get("providerName") or r.title
    adapter = a.get("adapter")
    if not adapter:
        raise ValueError(f"provider {name!r} has no adapter")
    rate = a.get("rateLimitPerMinute")
    if rate is None and adapter == "spotify":
        rate = DEFAULT_RATE_LIMIT
    return ProviderConfig(
        note_id=r.note_id, name=name, adapter=adapter, roles=tuple(a.get("roles") or ()), nouns=tuple(a.get("nouns") or ()),
        credential_file=a.get("credentialFile"), rate_limit_per_minute=int(rate) if rate is not None else None,
        mixxxlib_path=a.get("mixxxlibPath") or DEFAULT_MIXXXLIB_PATH, settings_path=a.get("settingsPath"),
        library_root=a.get("libraryRoot"), beets_config=a.get("beetsConfig"),
    )


def _pair(r: Record, by_note: dict[str, ProviderConfig]) -> PairConfig:
    a = r.attributes
    pid = a.get("pairId") or r.title
    def ref(role: str) -> ContainerRef:
        targets = r.relations.get(f"{role}Provider", ())
        if not targets or targets[0] not in by_note:
            raise ValueError(f"pair {pid!r}: ~{role}Provider does not point at a provider note")
        noun, cid = a.get(f"{role}Noun"), a.get(f"{role}ContainerId")
        if not noun or cid in (None, ""):
            raise ValueError(f"pair {pid!r}: {role}Noun and {role}ContainerId are required")
        return ContainerRef(by_note[targets[0]], str(noun), str(cid))
    return PairConfig(note_id=r.note_id, pair_id=pid, enabled=bool(a.get("enabled", False)), source=ref("source"),
                      library=ref("library"), note=a.get("note") or "")


def load_config(backend: StorageBackend) -> LibraryConfig:
    cfg = LibraryConfig()
    for r in backend.list("provider"):
        try:
            p = _provider(r)
        except ValueError as exc:
            cfg.problems.append(f"provider note {r.note_id} ({r.title}): {exc}")
            continue
        if p.name in cfg.providers:
            cfg.problems.append(f"provider name {p.name!r} is used by two notes")
        cfg.providers[p.name] = p
        cfg.providers_by_note[r.note_id] = p
    for r in backend.list("pair"):
        try:
            p = _pair(r, cfg.providers_by_note)
        except ValueError as exc:
            cfg.problems.append(f"pair note {r.note_id} ({r.title}): {exc}")
            continue
        if p.pair_id in cfg.pairs:
            cfg.problems.append(f"pair id {p.pair_id!r} is used by two notes")
        cfg.pairs[p.pair_id] = p
    for r in backend.list("tag_mapping"):
        a = r.attributes
        container = r.relations.get("container", ())
        if not container or not a.get("tagValue"):
            cfg.problems.append(f"tag mapping note {r.note_id} ({r.title}): needs ~container and tagValue")
            continue
        pair = r.relations.get("pair", ())
        cfg.tag_mappings.append(TagMappingConfig(r.note_id, container[0], str(a["tagValue"]), bool(a.get("enabled", False)),
                                                 pair[0] if pair else None))
    cfg.crate_rules = backend.list("crate_rule")
    for r in backend.list("binding"):
        a = r.attributes
        if a.get("kind") not in ("match", "notMatch") or not a.get("sourceItemId"):
            cfg.problems.append(f"binding note {r.note_id} ({r.title}): kind must be match|notMatch and sourceItemId is required")
            continue
        song = r.relations.get("song", ())
        cfg.bindings.append(BindingConfig(r.note_id, a["kind"], str(a["sourceItemId"]), tuple(str(x) for x in a.get("libraryItemId") or ()),
                                          song[0] if song else None, a.get("note") or ""))
    return cfg


def resolve_pair(cfg: LibraryConfig, pair_id: str | None) -> PairConfig:
    if pair_id:
        if pair_id not in cfg.pairs:
            raise UsageError(f"no pair {pair_id!r}; known: {', '.join(sorted(cfg.pairs)) or 'none'}")
        return cfg.pairs[pair_id]
    enabled = cfg.enabled_pairs()
    if len(enabled) == 1:
        return enabled[0]
    if not enabled:
        raise UsageError("no enabled pair; create one under TINKERTUNE/Pairs (or `tinkertune setup --add-pair …`)")
    raise UsageError("several enabled pairs; pass --pair " + "|".join(p.pair_id for p in enabled))


def wanted_containers(cfg: LibraryConfig, pair: PairConfig, source_containers: list[Record]) -> list[WantedContainer]:
    """The pair's source plus every enabled tag-mapping container measured against this pair (§6.3)."""
    out = [WantedContainer(pair.source, pair, (), True)]
    by_note = {r.note_id: r for r in source_containers}
    only_enabled = cfg.enabled_pairs()
    for m in cfg.tag_mappings:
        if not m.enabled:
            continue
        target_pair = m.pair_note_id or (only_enabled[0].note_id if len(only_enabled) == 1 else None)
        if target_pair != pair.note_id:
            continue
        rec = by_note.get(m.container_note_id)
        if rec is None:
            cfg.problems.append(f"tag mapping {m.note_id}: ~container does not point at a Source Container note")
            continue
        prov = cfg.providers.get(rec.attributes.get("provider"))
        if prov is None:
            cfg.problems.append(f"tag mapping {m.note_id}: container's provider {rec.attributes.get('provider')!r} is not configured")
            continue
        ref = ContainerRef(prov, str(rec.attributes.get("containerNoun")), str(rec.attributes.get("containerId")))
        for w in out:
            if w.ref == ref:
                out[out.index(w)] = WantedContainer(w.ref, w.pair, w.tag_values + (m.tag_value,), w.is_pair_source)
                break
        else:
            out.append(WantedContainer(ref, pair, (m.tag_value,), False))
    return out
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_config_records.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/config/records.py tests/test_config_records.py
git commit -m "feat(config): typed provider, pair, tag-mapping and binding records from configuration notes

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 7: Local state — index, leases, lock

**Files:**
- Create: `src/tinkertune/state/index.py`, `src/tinkertune/state/leases.py`, `src/tinkertune/state/lock.py`, `src/tinkertune/state/atomic.py`
- Test: `tests/test_state.py`

**Interfaces:**
- Produces: `Index` (see *Shared interfaces*), `Leases` (`load(path)`, `active(now)`, `lease(paths_or_ids, holder, now, ttl)`, `release(holder, all=False)`, `save()`), `ProcessLock(path, stale_seconds=3600)` context manager raising `LockedError`, `atomic_write_text(path, text)`.

- [ ] **Step 1: Write the failing tests**

`tests/test_state.py`:
```python
import json
from datetime import datetime, timedelta, timezone
import pytest
from tinkertune.core.records import Ref
from tinkertune.errors import LockedError
from tinkertune.state.index import Index
from tinkertune.state.leases import Leases
from tinkertune.state.lock import ProcessLock


def test_index_round_trip(tmp_path):
    p = tmp_path / "state" / "index.json"
    idx = Index.load(p)
    assert idx.get(Ref("song", "isrc:X")) is None
    idx.put(Ref("song", "isrc:X"), "n1", "sha256:abc", ["color/white"], {"Sync details": "c1", "Links": "c2"})
    idx.save()
    data = json.loads(p.read_text())
    assert data["schema"] == 1 and data["entries"]["song:isrc:X"] == {"note_id": "n1", "hash": "sha256:abc", "tags": ["color/white"],
                                                                     "children": {"Sync details": "c1", "Links": "c2"}}
    idx2 = Index.load(p)
    assert idx2.note_id_for(Ref("song", "isrc:X")) == "n1" and idx2.known_ids() == {Ref("song", "isrc:X"): "n1"}
    assert idx2.entries_of("song") == {"isrc:X": data["entries"]["song:isrc:X"]}


def test_leases(tmp_path):
    p = tmp_path / "leases.json"
    now = datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    l = Leases.load(p)
    l.lease(["isrc:A", "isrc:B"], "laptop:1", now, timedelta(hours=1))
    l.save()
    l = Leases.load(p)
    assert {x["identity"] for x in l.active(now + timedelta(minutes=59))} == {"isrc:A", "isrc:B"}
    assert l.active(now + timedelta(minutes=61)) == []
    l.lease(["isrc:C"], "desktop:2", now, timedelta(hours=1))
    l.release("laptop:1")
    assert [x["identity"] for x in l.active(now)] == ["isrc:C"]
    l.release("nobody", all=True)
    assert l.active(now) == []


def test_process_lock(tmp_path):
    p = tmp_path / ".lock"
    with ProcessLock(p):
        with pytest.raises(LockedError):
            with ProcessLock(p):
                pass
    with ProcessLock(p):
        pass
    p.write_text(json.dumps({"pid": 999999, "acquired_at": "2000-01-01T00:00:00Z"}))
    with ProcessLock(p):      # stale: taken over
        pass
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_state.py -v` → FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement**

`src/tinkertune/state/atomic.py`: copy `~/src/tunetracker/bin/lib/atomic.py` verbatim (it exposes `atomic_write_text(path, text)` writing via a temp file and `os.replace`, creating parent directories). If it does not create parents, add `path.parent.mkdir(parents=True, exist_ok=True)` first.

`src/tinkertune/state/index.py`:
```python
"""state/index.json (§8): record key → note id, hash of the system attributes and memberships last
written, the mapped tag set last written, and the ids of the system children. Updated after every
individual create and after every applied plan. Disposable: `tinkertune index rebuild` reconstructs it."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tinkertune.core.records import Ref
from tinkertune.state.atomic import atomic_write_text

SCHEMA = 1


class Index:
    def __init__(self, path: Path, entries: dict[str, dict[str, Any]] | None = None):
        self.path = Path(path)
        self.entries: dict[str, dict[str, Any]] = entries or {}

    @classmethod
    def load(cls, path: Path) -> "Index":
        path = Path(path)
        if not path.exists():
            return cls(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(path, dict(data.get("entries") or {}))

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps({"schema": SCHEMA, "entries": self.entries}, indent=1, sort_keys=True, ensure_ascii=False) + "\n")

    def get(self, ref: Ref) -> dict[str, Any] | None:
        return self.entries.get(ref.key())

    def put(self, ref: Ref, note_id: str, hash_: str | None, tags: list[str], children: dict[str, str]) -> None:
        self.entries[ref.key()] = {"note_id": note_id, "hash": hash_, "tags": sorted(tags), "children": dict(children)}

    def note_id_for(self, ref: Ref) -> str | None:
        e = self.get(ref)
        return e["note_id"] if e else None

    def known_ids(self) -> dict[Ref, str]:
        return {Ref.from_key(k): e["note_id"] for k, e in self.entries.items()}

    def entries_of(self, type_: str) -> dict[str, dict[str, Any]]:
        return {k.split(":", 1)[1]: e for k, e in self.entries.items() if k.startswith(type_ + ":")}
```

`src/tinkertune/state/leases.py`:
```python
"""state/leases.json: research batch leases (§8, §9.6). One hour TTL; stale entries expire on their own."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from tinkertune.state.atomic import atomic_write_text

FMT = "%Y-%m-%dT%H:%M:%SZ"
LEASE_TTL = timedelta(hours=1)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Leases:
    def __init__(self, path: Path, leases: list[dict[str, Any]]):
        self.path, self.leases = Path(path), leases

    @classmethod
    def load(cls, path: Path) -> "Leases":
        path = Path(path)
        if not path.exists():
            return cls(path, [])
        return cls(path, list(json.loads(path.read_text(encoding="utf-8")).get("leases") or []))

    def save(self) -> None:
        atomic_write_text(self.path, json.dumps({"schema": 1, "leases": self.leases}, indent=1, ensure_ascii=False) + "\n")

    def active(self, now: datetime) -> list[dict[str, Any]]:
        out = []
        for l in self.leases:
            try:
                exp = datetime.strptime(l["expires_at"], FMT).replace(tzinfo=timezone.utc)
            except (KeyError, ValueError):
                continue
            if exp > now:
                out.append(l)
        return out

    def lease(self, identities: list[str], holder: str, now: datetime, ttl: timedelta = LEASE_TTL) -> str:
        exp = (now + ttl).strftime(FMT)
        self.leases = self.active(now)
        mine = {l["identity"] for l in self.leases if l.get("holder") == holder}
        for ident in identities:
            if ident not in mine:
                self.leases.append({"identity": ident, "holder": holder, "researching_since": now.strftime(FMT), "expires_at": exp})
        return exp

    def release(self, holder: str, all: bool = False) -> int:
        before = len(self.leases)
        self.leases = [] if all else [l for l in self.leases if l.get("holder") != holder]
        return before - len(self.leases)
```

`src/tinkertune/state/lock.py`: copy `~/src/tunetracker/bin/lib/lock.py` and change: `from lib.atomic` → `from tinkertune.state.atomic`; `class LockHeld(Exception)` → `from tinkertune.errors import LockedError` and raise `LockedError(f"another tinkertune process holds {self.path} (pid {pid}, since {acquired}); it expires after an hour")` where the port raised `LockHeld`. Keep `STALE_SECONDS = 3600`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_state.py -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/state tests/test_state.py
git commit -m "feat(state): index, research leases and the local process lock

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 8: CLI session, `backend` and `unlock` commands

**Files:**
- Create: `src/tinkertune/cli/_context.py`, `src/tinkertune/cli/backend_cmd.py`, `src/tinkertune/cli/unlock.py`, `src/tinkertune/backends/registry.py`
- Modify: `src/tinkertune/cli/__init__.py` (register commands)
- Test: `tests/test_cli_backend.py`, `tests/helpers.py`

**Interfaces:**
- Produces: `Session` (`selection`, `marker`, `backend`, `library`, `config`, `paths`, `index`, `holder`) and `open_session(ctx, *, writing, features=(), need_config=True, allow_none=False) -> Session`; `Session.locked()` context manager taking both locks; `backends.registry.make_backend(selection) -> StorageBackend`; `backends.registry.probe_default(url, token)`; `tinkertune backend [--json]`; `tinkertune unlock [--force]`.
- `tests/helpers.py`: `fake_project(tmp_path, caps=None) -> Path` writes a `TINKERTUNE.md` with `backend: fake`, runs `FakeBackend.setup`, seeds the two providers and the `world-bass` pair from Task 6's fixture, returns the project dir; `run(args, cwd) -> (code, out, err)` invokes `tinkertune.cli.main` with the cwd patched.

- [ ] **Step 1: Write the failing tests**

`tests/helpers.py`:
```python
from __future__ import annotations

import contextlib
import io
import os
from pathlib import Path

from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.cli import main
from tinkertune.core.features import Capability


def fake_project(tmp_path: Path, caps: frozenset[Capability] | None = None, providers: bool = True) -> Path:
    root = tmp_path / "proj"
    (root / "state").mkdir(parents=True)
    caps = frozenset(Capability) if caps is None else caps
    b = FakeBackend(path=root / "state" / "fake.json", capabilities=caps)
    b.setup(LibrarySpec("Test Library", None))
    if providers:
        b.open()
        sp = b.create_config("provider", "Spotify", {"providerName": "spotify", "adapter": "spotify", "roles": ["source"],
                                                    "nouns": ["playlist"], "credentialFile": str(tmp_path / "spotify.json")}, {})
        mx = b.create_config("provider", "Mixxx", {"providerName": "mixxx", "adapter": "mixxx", "roles": ["library"],
                                                  "nouns": ["crate", "playlist", "library"], "mixxxlibPath": "mixxxlib",
                                                  "libraryRoot": str(tmp_path / "music"), "beetsConfig": str(tmp_path / "beets.yaml")}, {})
        b.create_config("pair", "world-bass", {"pairId": "world-bass", "enabled": True, "sourceNoun": "playlist",
                                               "sourceContainerId": "3QxQjPKOLDbjtJRUEe7VLi", "libraryNoun": "crate", "libraryContainerId": "1"},
                        {"sourceProvider": sp, "libraryProvider": mx})
    caps_yaml = "".join(f"  - {c.value}\n" for c in sorted(caps, key=lambda c: c.value))
    (root / "TINKERTUNE.md").write_text(f"---\nbackend: fake\nfake_state: state/fake.json\nfake_capabilities:\n{caps_yaml}---\n")
    return root


def run(args: list[str], cwd: Path, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    old = os.getcwd()
    os.chdir(cwd)
    saved = {k: os.environ.get(k) for k in (env or {})}
    os.environ.update(env or {})
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(args)
    finally:
        os.chdir(old)
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return code, out.getvalue(), err.getvalue()
```

`tests/test_cli_backend.py`:
```python
import json
from tinkertune.core.features import Capability
from tests.helpers import fake_project, run


def test_backend_reports_selection_and_capabilities(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["backend", "--json"], root)
    assert code == 0, err
    d = json.loads(out)
    assert d["backend"] == "fake" and d["step"] == 2 and d["library"]["title"] == "Test Library"
    assert set(d["capabilities"]) == {"multi_parent", "interactive_widgets", "collection_views"} and d["lock"] is None
    code, out, _ = run(["backend"], root)
    assert "backend: fake" in out and "step 2 (TINKERTUNE.md)" in out


def test_backend_reports_a_held_lock(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    FakeBackend(path=root / "state" / "fake.json").lock("desktop:7", 3600)
    code, out, _ = run(["backend", "--json"], root)
    assert json.loads(out)["lock"]["holder"] == "desktop:7"


def test_unlock_force_clears_a_foreign_lock(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    FakeBackend(path=root / "state" / "fake.json").lock("desktop:7", 3600)
    code, out, err = run(["unlock"], root)
    assert code == 5 and "desktop:7" in err
    code, out, err = run(["unlock", "--force"], root)
    assert code == 0 and "cleared" in out
    assert json.loads(run(["backend", "--json"], root)[1])["lock"] is None


def test_no_marker_and_no_default_trilium_exits_3(tmp_path, monkeypatch):
    import tinkertune.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [])
    code, out, err = run(["backend"], tmp_path, env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 3 and "set up Trilium" in err


def test_feature_gate_exits_7_naming_feature(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.INTERACTIVE_WIDGETS})
    from tinkertune.cli._context import open_session
    import typer
    ctx = typer.Context(typer.main.get_command(__import__("tinkertune.cli").cli.app))
    from tinkertune.cli import Globals
    ctx.obj = Globals(cwd=root)
    import pytest
    from tinkertune.errors import CapabilityUnsupported
    with pytest.raises(CapabilityUnsupported) as e:
        open_session(ctx, writing=False, features=("views.collections", "dashboard.widgets"))
    assert e.value.feature == "dashboard.widgets"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_backend.py -v` → FAIL (`ModuleNotFoundError: tests.helpers` or missing commands).

- [ ] **Step 3: Implement**

`src/tinkertune/backends/registry.py`:
```python
"""Backend construction from a Selection. The only module that names every backend."""
from __future__ import annotations

from pathlib import Path

from tinkertune.backends.interface import StorageBackend
from tinkertune.config.selection import Selection
from tinkertune.core.features import Capability
from tinkertune.errors import UsageError


def make_backend(sel: Selection) -> StorageBackend:
    if sel.backend == "fake":
        from tinkertune.backends.fake import FakeBackend
        m = sel.marker
        path = (sel.root / m.fake_state) if (m and m.fake_state) else None
        caps = frozenset(Capability(c) for c in m.fake_capabilities) if (m and m.fake_capabilities is not None) else frozenset(Capability)
        return FakeBackend(path=path, capabilities=caps)
    if sel.backend == "trilium":
        from tinkertune.backends.trilium.backend import TriliumBackend, read_token
        token = sel.etapi_token or read_token(sel.etapi_token_file)
        return TriliumBackend(sel.etapi_url, token, sel.library_id)
    raise UsageError(f"backend {sel.backend!r} is not available")


def probe_default(url: str, token: str) -> list[tuple[str, str]]:
    """§3 step 3: libraries labelled #tinkertuneLibrary at the default ETAPI url, within two seconds."""
    from tinkertune.backends.trilium.etapi import EtapiClient
    client = EtapiClient(url, token, timeout=2.0)
    return [(n["noteId"], n["title"]) for n in client.search("#tinkertuneLibrary", fast=True)]
```

Until Task 9 exists, `probe_default` raises `ImportError` for a real Trilium; the tests above monkeypatch it. Task 9 fills the module in.

`src/tinkertune/cli/_context.py`:
```python
"""Open the library the way every command does: select → open → gate features → load config → locks."""
from __future__ import annotations

import contextlib
import os
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import typer

from tinkertune.backends.interface import Library, StorageBackend
from tinkertune.backends.registry import make_backend, probe_default
from tinkertune.config.marker import Marker
from tinkertune.config.records import LibraryConfig, load_config
from tinkertune.config.selection import Flags, Selection, select
from tinkertune.core import features as F
from tinkertune.state.index import Index
from tinkertune.state.lock import ProcessLock
from tinkertune.state.paths import StatePaths

LOCK_TTL = 3600
WRITING_COMMANDS = ("sync", "fetch", "link", "transition")


def default_holder() -> str:
    return os.environ.get("TINKERTUNE_HOLDER") or f"{socket.gethostname()}:{os.getpid()}"


@dataclass
class Session:
    selection: Selection
    marker: Marker | None
    backend: StorageBackend
    library: Library
    config: LibraryConfig
    paths: StatePaths | None
    index: Index | None
    holder: str

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Both locks (§5.4, §8): the local file and the #tinkertuneLock label."""
        assert self.paths is not None, "a writing command always has a marker (§3)"
        with ProcessLock(self.paths.lock_path):
            self.backend.lock(self.holder, LOCK_TTL)
            try:
                yield
            finally:
                self.backend.unlock(self.holder)


def open_session(ctx: typer.Context, *, writing: bool, features: tuple[str, ...] = (), need_config: bool = True,
                 allow_none: bool = False) -> Session:
    g = ctx.obj
    sel = select(Flags(trilium=g.trilium, obsidian=g.obsidian), g.cwd, os.environ, probe_default, writing=writing, allow_none=allow_none)
    if sel.backend is None:
        raise typer.Exit(0)  # only setup asks for allow_none and handles step 4 itself
    backend = make_backend(sel)
    library = backend.open()
    F.check(features, library.capabilities)
    config = load_config(backend) if need_config else LibraryConfig()
    paths = StatePaths(sel.root) if sel.root else None
    index = Index.load(paths.index_path) if paths else None
    return Session(sel, sel.marker, backend, library, config, paths, index, default_holder())
```

`src/tinkertune/cli/backend_cmd.py`:
```python
from __future__ import annotations

import json

import typer

from tinkertune.cli._context import open_session

STEP_NAMES = {1: "--trilium flag", 2: "TINKERTUNE.md", 3: "default Trilium (#tinkertuneLibrary search)", 4: "nothing"}


def backend(ctx: typer.Context, json_out: bool = typer.Option(False, "--json")) -> None:
    """Which backend and library were chosen, by which step, version, capabilities and lock."""
    s = open_session(ctx, writing=False, need_config=False)
    lock = s.backend.lock_status()
    doc = {
        "backend": s.library.backend, "step": s.selection.step, "step_name": STEP_NAMES[s.selection.step],
        "root": str(s.selection.root) if s.selection.root else None,
        "library": {"id": s.library.library_id, "title": s.library.title},
        "version": s.library.version, "recorded_version": s.marker.trilium_version if s.marker else None,
        "capabilities": sorted(c.value for c in s.library.capabilities),
        "lock": {"holder": lock.holder, "expires_at": lock.expires_at} if lock else None,
    }
    if json_out:
        typer.echo(json.dumps(doc, indent=2))
        return
    typer.echo(f"backend: {doc['backend']}  (step {doc['step']} ({doc['step_name']}))")
    typer.echo(f"library: {doc['library']['title']} [{doc['library']['id']}]  root: {doc['root'] or '-'}")
    typer.echo(f"version: {doc['version'] or '-'}  recorded: {doc['recorded_version'] or '-'}")
    typer.echo("capabilities: " + ", ".join(doc["capabilities"]))
    typer.echo("lock: " + (f"held by {lock.holder} until {lock.expires_at}" if lock else "none"))
```

`src/tinkertune/cli/unlock.py`:
```python
from __future__ import annotations

import typer

from tinkertune.cli._context import open_session
from tinkertune.errors import LockedError


def unlock(ctx: typer.Context, force: bool = typer.Option(False, "--force", help="clear a lock held by someone else")) -> None:
    """Release the library lock; --force clears a stale one left by another process."""
    s = open_session(ctx, writing=False, need_config=False)
    cur = s.backend.lock_status()
    if cur is None:
        typer.echo("no lock held")
        return
    if cur.holder != s.holder and not force:
        raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; pass --force to clear it")
    s.backend.unlock(s.holder, force=True)
    if s.paths and s.paths.lock_path.exists() and force:
        s.paths.lock_path.unlink()
    typer.echo(f"cleared lock held by {cur.holder}")
```

Register in `cli/__init__.py` after `_root`:
```python
from tinkertune.cli.backend_cmd import backend as _backend_cmd   # noqa: E402
from tinkertune.cli.unlock import unlock as _unlock_cmd           # noqa: E402
app.command("backend")(_backend_cmd)
app.command("unlock")(_unlock_cmd)
```
(Each later task adds its own two lines here.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cli_backend.py tests/test_cli_smoke.py -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/cli src/tinkertune/backends/registry.py tests/helpers.py tests/test_cli_backend.py
git commit -m "feat(cli): session opening with the feature gate, backend and unlock commands

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 9: The ETAPI client

**Files:**
- Create: `src/tinkertune/backends/trilium/__init__.py`, `src/tinkertune/backends/trilium/etapi.py`
- Test: `tests/test_etapi.py`

**Interfaces:**
- Produces: `EtapiError(status, body)`, `EtapiClient(base_url, token, timeout=10.0, session=None)` with `calls: int` and the methods below; `parse_version("0.106.0") -> (0, 106, 0)`; `read_token(path) -> str` (raises `UsageError` when the file is missing or empty).

```python
app_info() -> dict
get_note(note_id) -> dict                      # noteId, title, type, mime, attributes[], parentNoteIds[], childNoteIds[], parentBranchIds[]
get_content(note_id) -> str
put_content(note_id, text) -> None
create_note(parent_id, title, type_, content="", mime=None, position=None, is_expanded=None) -> tuple[dict, dict]   # (note, branch)
patch_note(note_id, **fields) -> dict
search(query, ancestor=None, include_archived=True, fast=False, limit=None) -> list[dict]
create_attribute(note_id, type_, name, value="", inheritable=False, position=None) -> dict
patch_attribute(attribute_id, value=None, position=None) -> dict
delete_attribute(attribute_id) -> None
create_branch(note_id, parent_id, position=None, is_expanded=None) -> dict
get_branch(branch_id) -> dict
patch_branch(branch_id, **fields) -> dict
delete_branch(branch_id) -> None
delete_note(note_id) -> None                   # test teardown only; the backend never calls it
```

- [ ] **Step 1: Write the failing tests**

`tests/test_etapi.py` uses a recording fake session:
```python
import json
import pytest
import requests
from tinkertune.backends.trilium.etapi import EtapiClient, EtapiError, parse_version, read_token
from tinkertune.errors import BackendUnreachable, UsageError


class Resp:
    def __init__(self, status, body=None, text=None):
        self.status_code, self._body, self.text = status, body, text if text is not None else (json.dumps(body) if body is not None else "")
    def json(self):
        return self._body


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_auth_header_and_app_info():
    s = Session([Resp(200, {"appVersion": "0.106.0", "dbVersion": 233})])
    c = EtapiClient("http://x:8080/etapi/", "tok", session=s)
    assert c.app_info()["appVersion"] == "0.106.0" and c.calls == 1
    m, url, kw = s.calls[0]
    assert (m, url) == ("GET", "http://x:8080/etapi/app-info") and kw["headers"]["Authorization"] == "tok" and kw["timeout"] == 10.0


def test_search_params_and_create_note():
    s = Session([Resp(200, {"results": [{"noteId": "a", "title": "A"}]}),
                 Resp(201, {"note": {"noteId": "n"}, "branch": {"branchId": "b"}})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.search('#tinkertuneType=song #identity="isrc:X"', ancestor="lib", fast=True) == [{"noteId": "a", "title": "A"}]
    assert s.calls[0][2]["params"] == {"search": '#tinkertuneType=song #identity="isrc:X"', "ancestorNoteId": "lib",
                                      "includeArchivedNotes": "true", "fastSearch": "true"}
    note, branch = c.create_note("p", "T", "text", "<p>x</p>")
    assert note["noteId"] == "n" and branch["branchId"] == "b"
    assert s.calls[1][2]["json"] == {"parentNoteId": "p", "title": "T", "type": "text", "content": "<p>x</p>"}


def test_put_content_is_text_plain():
    s = Session([Resp(204)])
    EtapiClient("http://x/etapi", "t", session=s).put_content("n", "hello")
    m, url, kw = s.calls[0]
    assert (m, url) == ("PUT", "http://x/etapi/notes/n/content") and kw["data"] == b"hello" and kw["headers"]["Content-Type"] == "text/plain"


def test_errors():
    s = Session([Resp(404, {"status": 404, "code": "NOTE_NOT_FOUND", "message": "nope"})])
    with pytest.raises(EtapiError) as e:
        EtapiClient("http://x/etapi", "t", session=s).get_note("zz")
    assert e.value.status == 404 and "NOTE_NOT_FOUND" in str(e.value)
    s = Session([requests.ConnectionError("refused")])
    with pytest.raises(BackendUnreachable):
        EtapiClient("http://x/etapi", "t", session=s).app_info()
    s = Session([requests.Timeout("slow")])
    with pytest.raises(BackendUnreachable):
        EtapiClient("http://x/etapi", "t", session=s).app_info()


def test_parse_version():
    assert parse_version("0.106.0") == (0, 106, 0) and parse_version("0.104.0-beta") == (0, 104, 0)
    assert parse_version("garbage") == (0,)


def test_read_token(tmp_path):
    p = tmp_path / "tok"
    with pytest.raises(UsageError):
        read_token(str(p))
    p.write_text("  secret \n")
    assert read_token(str(p)) == "secret"
    p.write_text("\n")
    with pytest.raises(UsageError):
        read_token(str(p))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_etapi.py -v` → FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `backends/trilium/etapi.py`**

```python
"""Thin ETAPI client over `requests` (plan decision 1). Eleven endpoints, one method each,
every call counted so the timing test can report ETAPI volume."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import requests

from tinkertune.errors import BackendUnreachable, UsageError


class EtapiError(Exception):
    def __init__(self, status: int, body: Any):
        self.status, self.body = status, body
        super().__init__(f"ETAPI {status}: {body}")


def parse_version(s: str | None) -> tuple[int, ...]:
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", s or "")
    return tuple(int(x) for x in m.groups()) if m else (0,)


def read_token(path: str | None) -> str:
    if not path:
        raise UsageError("no ETAPI token: set etapi_token_file in TINKERTUNE.md or $TINKERTUNE_ETAPI_TOKEN")
    p = Path(path).expanduser()
    if not p.is_file():
        raise UsageError(f"ETAPI token file {p} does not exist; create a token in Trilium (Options → ETAPI) and store it there")
    tok = p.read_text(encoding="utf-8").strip()
    if not tok:
        raise UsageError(f"ETAPI token file {p} is empty")
    return tok


class EtapiClient:
    def __init__(self, base_url: str, token: str, timeout: float = 10.0, session: Any | None = None):
        self.base = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = session or requests.Session()
        self.calls = 0

    def _req(self, method: str, path: str, *, params: dict | None = None, json: Any = None, data: bytes | None = None,
             content_type: str | None = None, expect_json: bool = True) -> Any:
        headers = {"Authorization": self.token}
        if content_type:
            headers["Content-Type"] = content_type
        self.calls += 1
        try:
            r = self.session.request(method, f"{self.base}{path}", headers=headers, params=params, json=json, data=data, timeout=self.timeout)
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise BackendUnreachable(f"Trilium is unreachable at {self.base}: {exc}") from exc
        if r.status_code >= 400:
            try:
                body = r.json()
            except ValueError:
                body = r.text
            raise EtapiError(r.status_code, body)
        if r.status_code == 204 or not expect_json:
            return r.text if not expect_json else None
        return r.json()

    # ── instance ──
    def app_info(self) -> dict:
        return self._req("GET", "/app-info")

    # ── notes ──
    def get_note(self, note_id: str) -> dict:
        return self._req("GET", f"/notes/{note_id}")

    def get_content(self, note_id: str) -> str:
        return self._req("GET", f"/notes/{note_id}/content", expect_json=False)

    def put_content(self, note_id: str, text: str) -> None:
        self._req("PUT", f"/notes/{note_id}/content", data=text.encode("utf-8"), content_type="text/plain", expect_json=False)

    def create_note(self, parent_id: str, title: str, type_: str, content: str = "", mime: str | None = None,
                    position: int | None = None, is_expanded: bool | None = None) -> tuple[dict, dict]:
        body: dict[str, Any] = {"parentNoteId": parent_id, "title": title, "type": type_, "content": content}
        if mime:
            body["mime"] = mime
        if position is not None:
            body["notePosition"] = position
        if is_expanded is not None:
            body["isExpanded"] = is_expanded
        r = self._req("POST", "/create-note", json=body)
        return r["note"], r["branch"]

    def patch_note(self, note_id: str, **fields: Any) -> dict:
        return self._req("PATCH", f"/notes/{note_id}", json=fields)

    def delete_note(self, note_id: str) -> None:
        self._req("DELETE", f"/notes/{note_id}", expect_json=False)

    def search(self, query: str, ancestor: str | None = None, include_archived: bool = True, fast: bool = False,
               limit: int | None = None) -> list[dict]:
        params: dict[str, Any] = {"search": query}
        if ancestor:
            params["ancestorNoteId"] = ancestor
        if include_archived:
            params["includeArchivedNotes"] = "true"
        if fast:
            params["fastSearch"] = "true"
        if limit is not None:
            params["limit"] = limit
        return list(self._req("GET", "/notes", params=params)["results"])

    # ── attributes ──
    def create_attribute(self, note_id: str, type_: str, name: str, value: str = "", inheritable: bool = False,
                         position: int | None = None) -> dict:
        body: dict[str, Any] = {"noteId": note_id, "type": type_, "name": name, "value": value, "isInheritable": inheritable}
        if position is not None:
            body["position"] = position
        return self._req("POST", "/attributes", json=body)

    def patch_attribute(self, attribute_id: str, value: str | None = None, position: int | None = None) -> dict:
        body: dict[str, Any] = {}
        if value is not None:
            body["value"] = value
        if position is not None:
            body["position"] = position
        return self._req("PATCH", f"/attributes/{attribute_id}", json=body)

    def delete_attribute(self, attribute_id: str) -> None:
        self._req("DELETE", f"/attributes/{attribute_id}", expect_json=False)

    # ── branches ──
    def create_branch(self, note_id: str, parent_id: str, position: int | None = None, is_expanded: bool | None = None) -> dict:
        body: dict[str, Any] = {"noteId": note_id, "parentNoteId": parent_id}
        if position is not None:
            body["notePosition"] = position
        if is_expanded is not None:
            body["isExpanded"] = is_expanded
        return self._req("POST", "/branches", json=body)

    def get_branch(self, branch_id: str) -> dict:
        return self._req("GET", f"/branches/{branch_id}")

    def patch_branch(self, branch_id: str, **fields: Any) -> dict:
        return self._req("PATCH", f"/branches/{branch_id}", json=fields)

    def delete_branch(self, branch_id: str) -> None:
        self._req("DELETE", f"/branches/{branch_id}", expect_json=False)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_etapi.py -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/backends/trilium tests/test_etapi.py
git commit -m "feat(trilium): thin ETAPI client

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 10: The Trilium backend — notes, attributes, memberships, system notes, links, lock

**Files:**
- Create: `src/tinkertune/backends/trilium/schema.py`, `src/tinkertune/backends/trilium/backend.py`, `tests/fake_etapi.py`, `tests/conformance/test_trilium.py`, `tests/conformance/test_trilium_live.py`
- Test: `tests/test_trilium_backend.py`, `tests/conformance/test_trilium.py`

**Interfaces:**
- Produces: `TriliumBackend(etapi_url, token, library_id, client=None)` implementing `StorageBackend` with `MIN_VERSION = (0, 104, 0)`, `CAPABILITIES = frozenset(Capability)`, plus the conformance test hooks `parents_of`, `read_system_note`, `corrupt_links`; `schema.py` constants used by Task 11: `ROLE_LABEL = "tinkertuneRole"`, `TYPE_LABEL`, `template_attributes(type_, adapters) -> list[tuple[str, str]]`, `COLLECTION_ROLES`, `TEMPLATE_TITLES`.
- `tests/fake_etapi.py`: `FakeEtapi()` exposes the `EtapiClient` method surface over an in-memory store with Trilium's semantics for attribute inheritance (owned + template's owned + ancestors' inheritable), `parentNoteIds`/`childNoteIds`/`parentBranchIds`, `DELETE /branches` deleting the note on its last branch, and a search parser for conjunctions of `#name`, `#!name`, `#name=value`, `#name="value"`, with `ancestorNoteId` and archived filtering. It also counts `calls`.

**Mapping decisions (from plan decision 1 and 3):**
- A content note's type is the inherited label `tinkertuneType` from its template; `list(type)` searches `#tinkertuneType=<type> #!template` under the library with `includeArchivedNotes=true`. `find` adds `#identity="<identity>"` (double quotes, with `"` and `\` escaped).
- Owned attributes = `[a for a in note["attributes"] if a["noteId"] == note["noteId"]]`. Multi-valued labels are several labels of the same name, ordered by `position`.
- Relations whose value cannot be patched are deleted and recreated. Labels are patched in place.
- Clones: when `multi_parent`, a song's parents are `{Songs} ∪ targets(album, artists, wantedIn, playableIn)`; adds first (`POST /branches`), removals after (`DELETE /branches/{id}`), and a removal that would leave no branch raises `RuntimeError("refusing to remove the last branch of …")`.
- System children (`Sync details`, `Links`) carry `#tinkertuneSystem` and `#archived`; they are found in bulk with one search `#tinkertuneSystem` under the library and grouped by `parentNoteIds`.
- The lock is the owned label `tinkertuneLock` on the library note.

- [ ] **Step 1: Write the fake ETAPI and the failing tests**

`tests/fake_etapi.py`:
```python
"""An in-memory ETAPI with the semantics the backend relies on. Not a Trilium; the live suite is."""
from __future__ import annotations

import re
import uuid
from typing import Any

from tinkertune.backends.trilium.etapi import EtapiError

_TERM = re.compile(r'#(!?)([A-Za-z][A-Za-z0-9:]*)(?:=("((?:[^"\\]|\\.)*)"|([^\s]+)))?')


class FakeEtapi:
    def __init__(self, version: str = "0.106.0"):
        self.version = version
        self.notes: dict[str, dict] = {}        # noteId → {title, type, mime, content}
        self.attrs: dict[str, dict] = {}        # attributeId → {attributeId, noteId, type, name, value, position, isInheritable}
        self.branches: dict[str, dict] = {}     # branchId → {branchId, noteId, parentNoteId, notePosition, isExpanded}
        self.calls = 0
        self.notes["root"] = {"title": "root", "type": "text", "mime": "text/html", "content": ""}

    # ── helpers ──
    def _id(self) -> str:
        return uuid.uuid4().hex[:12]

    def _parents(self, nid: str) -> list[str]:
        return [b["parentNoteId"] for b in self.branches.values() if b["noteId"] == nid]

    def _children(self, nid: str) -> list[str]:
        return [b["noteId"] for b in sorted(self.branches.values(), key=lambda b: b["notePosition"]) if b["parentNoteId"] == nid]

    def _owned(self, nid: str) -> list[dict]:
        return sorted((a for a in self.attrs.values() if a["noteId"] == nid), key=lambda a: a["position"])

    def _all_attrs(self, nid: str, seen: set[str] | None = None) -> list[dict]:
        seen = seen or set()
        if nid in seen:
            return []
        seen.add(nid)
        out = list(self._owned(nid))
        for a in self._owned(nid):
            if a["type"] == "relation" and a["name"] == "template" and a["value"] in self.notes:
                out.extend(self._owned(a["value"]))
        for p in self._parents(nid):
            out.extend(a for a in self._all_attrs(p, seen) if a["isInheritable"])
        return out

    def _ancestors(self, nid: str) -> set[str]:
        out, stack = set(), [nid]
        while stack:
            for p in self._parents(stack.pop()):
                if p not in out:
                    out.add(p)
                    stack.append(p)
        return out

    def _note(self, nid: str) -> dict:
        if nid not in self.notes:
            raise EtapiError(404, {"code": "NOTE_NOT_FOUND", "message": nid})
        n = self.notes[nid]
        return {"noteId": nid, "title": n["title"], "type": n["type"], "mime": n["mime"], "attributes": self._all_attrs(nid),
                "parentNoteIds": self._parents(nid), "childNoteIds": self._children(nid),
                "parentBranchIds": [b["branchId"] for b in self.branches.values() if b["noteId"] == nid]}

    # ── client surface ──
    def app_info(self) -> dict:
        self.calls += 1
        return {"appVersion": self.version, "dbVersion": 233}

    def get_note(self, nid: str) -> dict:
        self.calls += 1
        return self._note(nid)

    def get_content(self, nid: str) -> str:
        self.calls += 1
        return self._note(nid) and self.notes[nid]["content"]

    def put_content(self, nid: str, text: str) -> None:
        self.calls += 1
        self._note(nid)
        self.notes[nid]["content"] = text

    def create_note(self, parent_id, title, type_, content="", mime=None, position=None, is_expanded=None):
        self.calls += 1
        self._note(parent_id)
        nid = self._id()
        self.notes[nid] = {"title": title, "type": type_, "mime": mime or ("text/html" if type_ == "text" else ""), "content": content}
        branch = self.create_branch(nid, parent_id, position, is_expanded)
        self.calls -= 1
        return self._note(nid), branch

    def patch_note(self, nid, **fields):
        self.calls += 1
        self._note(nid)
        self.notes[nid].update({k: v for k, v in fields.items() if k in ("title", "type", "mime")})
        return self._note(nid)

    def delete_note(self, nid: str) -> None:
        self.calls += 1
        for c in self._children(nid):
            if len(self._parents(c)) == 1:
                self.delete_note(c)
        self.notes.pop(nid, None)
        self.attrs = {k: a for k, a in self.attrs.items() if a["noteId"] != nid}
        self.branches = {k: b for k, b in self.branches.items() if b["noteId"] != nid and b["parentNoteId"] != nid}

    def search(self, query, ancestor=None, include_archived=True, fast=False, limit=None):
        self.calls += 1
        terms = _TERM.findall(query)
        assert terms, f"fake search understands only label terms, got {query!r}"
        out = []
        for nid in self.notes:
            if nid == "root":
                continue
            attrs = self._all_attrs(nid)
            labels = [a for a in attrs if a["type"] == "label"]
            ok = True
            for neg, name, _, quoted, bare in terms:
                want = quoted.replace('\\"', '"').replace("\\\\", "\\") if quoted else bare
                hits = [l for l in labels if l["name"] == name and (want is None or want == "" and not quoted and bare == "" or l["value"] == want)]
                if want is None or (want == "" and not quoted and not bare):
                    hits = [l for l in labels if l["name"] == name]
                if bool(hits) == bool(neg):
                    ok = False
                    break
            if not ok:
                continue
            if ancestor and ancestor not in self._ancestors(nid):
                continue
            if not include_archived and any(l["name"] == "archived" for l in labels):
                continue
            out.append(self._note(nid))
            if limit and len(out) >= limit:
                break
        return out

    def create_attribute(self, note_id, type_, name, value="", inheritable=False, position=None):
        self.calls += 1
        self._note(note_id)
        if type_ == "relation":
            self._note(value)
        aid = self._id()
        pos = position if position is not None else (max([a["position"] for a in self._owned(note_id)] or [0]) + 10)
        self.attrs[aid] = {"attributeId": aid, "noteId": note_id, "type": type_, "name": name, "value": value, "position": pos, "isInheritable": inheritable}
        return dict(self.attrs[aid])

    def patch_attribute(self, aid, value=None, position=None):
        self.calls += 1
        a = self.attrs.get(aid)
        if a is None:
            raise EtapiError(404, {"code": "ATTRIBUTE_NOT_FOUND"})
        if value is not None:
            if a["type"] == "relation":
                raise EtapiError(400, {"code": "PROPERTY_NOT_ALLOWED", "message": "relation value cannot be patched"})
            a["value"] = value
        if position is not None:
            a["position"] = position
        return dict(a)

    def delete_attribute(self, aid):
        self.calls += 1
        self.attrs.pop(aid, None)

    def create_branch(self, note_id, parent_id, position=None, is_expanded=None):
        self.calls += 1
        self._note(note_id); self._note(parent_id)
        for b in self.branches.values():
            if b["noteId"] == note_id and b["parentNoteId"] == parent_id:
                return dict(b)
        bid = self._id()
        pos = position if position is not None else (max([b["notePosition"] for b in self.branches.values() if b["parentNoteId"] == parent_id] or [0]) + 10)
        self.branches[bid] = {"branchId": bid, "noteId": note_id, "parentNoteId": parent_id, "notePosition": pos, "isExpanded": bool(is_expanded)}
        return dict(self.branches[bid])

    def get_branch(self, bid):
        self.calls += 1
        if bid not in self.branches:
            raise EtapiError(404, {"code": "BRANCH_NOT_FOUND"})
        return dict(self.branches[bid])

    def patch_branch(self, bid, **fields):
        self.calls += 1
        self.branches[bid].update({k: v for k, v in fields.items() if k in ("prefix", "notePosition", "isExpanded")})
        return dict(self.branches[bid])

    def delete_branch(self, bid):
        self.calls += 1
        b = self.branches.pop(bid, None)
        if b and not self._parents(b["noteId"]):
            self.delete_note(b["noteId"])
```

`tests/conformance/test_trilium.py`:
```python
import pytest
from tinkertune.backends.trilium.backend import TriliumBackend
from tests.conformance import suite
from tests.fake_etapi import FakeEtapi


def _make():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "Throwaway parent", "text")
    b = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    b.setup(suite.LibrarySpec("Conformance Library", parent["noteId"]))
    return b


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_trilium_backend_conforms_over_fake_etapi(check):
    check(_make())
```

`tests/test_trilium_backend.py` (the mapping decisions that the suite does not pin):
```python
import json
import pytest
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.core.plan import Create, SetMemberships, SetSystemAttributes
from tinkertune.core.records import Memberships, Ref
from tinkertune.errors import BackendUnreachable, NoLibraryError
from tests.conformance import suite
from tests.fake_etapi import FakeEtapi


def _backend(version="0.106.0"):
    etapi = FakeEtapi(version)
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "tok", None, client=etapi)
    b.setup(LibrarySpec("L", parent["noteId"]))
    return b, etapi


def test_min_version_is_enforced():
    b, _ = _backend("0.103.9")
    with pytest.raises(BackendUnreachable) as e:
        b.open()
    assert "0.104.0" in str(e.value)


def test_open_refuses_a_note_without_the_library_label():
    b, etapi = _backend()
    other, _ = etapi.create_note("root", "Not a library", "text")
    with pytest.raises(NoLibraryError):
        TriliumBackend("http://fake/etapi", "tok", other["noteId"], client=etapi).open()


def test_inherited_attributes_are_not_owned():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    song = b.find("song", suite.SONG.identity)
    raw = etapi.get_note(song.note_id)
    assert any(a["name"] == "tinkertuneType" and a["noteId"] != song.note_id for a in raw["attributes"]), "type label is inherited from the template"
    assert "tinkertuneType" not in song.attributes and "label:isrc" not in song.attributes
    assert song.has_template and song.inheritable_labels == ()


def test_relation_change_is_delete_and_create():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    other = Ref("album", "spotify:alb2")
    b.apply([Create(other, "Other", "<p/>", {"identity": other.identity, "albumName": "Other"}, Memberships())], {}, None)
    before = etapi.calls
    b.apply([SetMemberships(suite.SONG, Memberships(album=other, artists=(suite.ARTIST,), wanted_in=(suite.SRC,)))], {}, None)
    song = etapi.get_note(b.find("song", suite.SONG.identity).note_id)
    albums = [a for a in song["attributes"] if a["name"] == "album" and a["noteId"] == song["noteId"]]
    assert len(albums) == 1 and albums[0]["value"] == b.find("album", other.identity).note_id


def test_last_branch_refusal():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    song_id = b.find("song", suite.SONG.identity).note_id
    home = b.open().roles["songs"]
    for bid in [x for x in etapi.get_note(song_id)["parentBranchIds"] if etapi.get_branch(x)["parentNoteId"] == home]:
        etapi.branches.pop(bid)   # simulate an owner who removed the canonical branch by hand
    with pytest.raises(RuntimeError, match="last branch"):
        b.apply([SetMemberships(suite.SONG, Memberships())], {}, None)


def test_system_children_are_archived_and_bulk_loaded():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    calls = etapi.calls
    songs = b.list("song")
    assert etapi.calls - calls <= 3, "one search for songs, one for system children, one for identities at most"
    links_id = songs[0].system_children["Links"]
    assert {a["name"] for a in etapi.get_note(links_id)["attributes"] if a["noteId"] == links_id} >= {"tinkertuneSystem", "archived"}
    assert json.loads(etapi.get_content(links_id)) == {"links": []}


def test_multi_label_order_is_kept():
    b, etapi = _backend()
    b.open()
    b.apply(suite._seed_plan(), {}, None)
    b.apply([SetSystemAttributes(suite.SONG, {"identity": suite.SONG.identity, "artistNames": ["Zed", "Alpha"]})], {}, None)
    assert b.find("song", suite.SONG.identity).attributes["artistNames"] == ["Zed", "Alpha"]
```

`tests/conformance/test_trilium_live.py`:
```python
"""Runs the conformance suite against a real Trilium when TINKERTUNE_TEST_ETAPI_URL is set (§14).
Also needs TINKERTUNE_TEST_ETAPI_TOKEN_FILE and TINKERTUNE_TEST_PARENT_NOTE (a throwaway parent note id).
Everything it creates is deleted afterwards through the raw client; the backend itself never deletes."""
import os
import pytest
from tinkertune.backends.trilium.backend import TriliumBackend, read_token
from tinkertune.backends.trilium.etapi import EtapiClient
from tests.conformance import suite

URL = os.environ.get("TINKERTUNE_TEST_ETAPI_URL")
pytestmark = [pytest.mark.live, pytest.mark.skipif(not URL, reason="TINKERTUNE_TEST_ETAPI_URL not set; live suite skipped, never faked")]


@pytest.fixture
def live_backend():
    token = read_token(os.environ["TINKERTUNE_TEST_ETAPI_TOKEN_FILE"])
    client = EtapiClient(URL, token)
    b = TriliumBackend(URL, token, None, client=client)
    lib = b.setup(suite.LibrarySpec("TinkerTune conformance (throwaway)", os.environ["TINKERTUNE_TEST_PARENT_NOTE"]))
    yield b
    client.delete_note(lib.library_id)


@pytest.mark.parametrize("check", suite.ALL_CHECKS, ids=lambda c: c.__name__)
def test_live(live_backend, check):
    check(live_backend)


def test_live_archived_children_are_visible_to_the_tool(live_backend):
    live_backend.open()
    live_backend.apply(suite._seed_plan(), {}, None)
    song = live_backend.find("song", suite.SONG.identity)
    assert set(song.system_children) == {"Sync details", "Links"}
    assert live_backend.read_links(song).ok
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_trilium_backend.py tests/conformance/test_trilium.py -v` → FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Implement `backends/trilium/schema.py`**

```python
"""What the Trilium library is made of (§5): template definitions per type and the labels that
mark tool-owned notes. Only this package may name a provider's id labels (core/ may not)."""
from __future__ import annotations

from tinkertune.core import values as V

ROLE_LABEL = "tinkertuneRole"          # on every tool-owned note except templates (a template's labels are inherited)
TYPE_LABEL = V.TYPE_LABEL              # "tinkertuneType", on templates → inherited by instances
LIBRARY_LABEL = "tinkertuneLibrary"
LOCK_LABEL = "tinkertuneLock"
SYSTEM_LABEL = V.SYSTEM_LABEL

TEMPLATE_TITLES = {"song": "Song", "album": "Album", "artist": "Artist", "source_container": "Source Container",
                   "library_container": "Library Container", "provider": "Provider", "pair": "Pair",
                   "tag_mapping": "Tag Mapping", "crate_rule": "Crate Rule", "binding": "Binding"}

# role → (title, parent role or None for the library, note type, labels)
COLLECTION_ROLES: dict[str, tuple[str, str | None, str, dict[str, str]]] = {
    "config": ("TINKERTUNE", None, "text", {}),
    "templates": ("Templates", "config", "text", {}),
    "providers": ("Providers", "config", "book", {"viewType": "table"}),
    "pairs": ("Pairs", "config", "book", {"viewType": "table"}),
    "tagMappings": ("Tag Mappings", "config", "book", {"viewType": "table"}),
    "crateRules": ("Crate Rules", "config", "book", {"viewType": "table"}),
    "bindings": ("Bindings", "config", "book", {"viewType": "table"}),
    "songs": ("Songs", None, "book", {"viewType": "table"}),
    "pipeline": ("Pipeline", None, "search", {"searchString": f"#{TYPE_LABEL}=song #!template", "viewType": "board", "board:groupBy": "status",
                                             "hidePromotedAttributes": ""}),
    "albums": ("Albums", None, "book", {"viewType": "table"}),
    "artists": ("Artists", None, "book", {"viewType": "table"}),
    "sourceContainers": ("Source Containers", None, "book", {"viewType": "table"}),
    "libraryContainers": ("Library Containers", None, "book", {"viewType": "table"}),
}
TYPE_COLLECTION = {"song": "songs", "album": "albums", "artist": "artists", "source_container": "sourceContainers",
                   "library_container": "libraryContainers", "provider": "providers", "pair": "pairs",
                   "tag_mapping": "tagMappings", "crate_rule": "crateRules", "binding": "bindings"}
COLLAPSED_ROLES = ("songs", "albums", "artists", "sourceContainers", "libraryContainers")   # "children hidden from the tree"

RENDER_WIDGETS = {"widget:burnDown": ("Burn-down", "burn-down.jsx"), "widget:nextUp": ("Next up", "next-up.jsx"),
                  "widget:bundles": ("Bundles", "bundles.jsx")}
TEXT_WIDGETS = {"widget:lastSync": "Last sync", "widget:validation": "Validation findings", "widget:quickLinks": "Quick links"}
WIDGET_TITLE_TO_ROLE = {t: r for r, t in TEXT_WIDGETS.items()}

_DEF_TYPE = {V.AttrType.TEXT: "text", V.AttrType.NUMBER: "number", V.AttrType.DATE: "date",
             V.AttrType.DATETIME: "datetime", V.AttrType.BOOLEAN: "boolean"}


def template_attributes(type_: str, adapters: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """(attribute type, name, value) for a template note: #template, #tinkertuneType, the promoted
    definitions for every §6 attribute and relation, and #viewType=table on the collection-like types."""
    out: list[tuple[str, str, str]] = [("label", "template", ""), ("label", TYPE_LABEL, type_)]
    defs = list(V.SCHEMA[type_])
    if type_ in ("song", "album", "artist"):
        for adapter in adapters:
            for name in V.provider_id_labels(adapter):
                d = V.attr_def(type_, name)
                if d:
                    defs.append(d)
    for d in defs:
        multi = "multi" if d.multi else "single"
        out.append(("label", f"label:{d.name}", f"promoted,{multi},{_DEF_TYPE[d.type]}"))
    for rel, multi in V.RELATIONS[type_].items():
        out.append(("label", f"relation:{rel}", f"promoted,{'multi' if multi else 'single'}"))
    if type_ in ("album", "artist", "source_container", "library_container"):
        out.append(("label", "viewType", "table"))
    return out
```

- [ ] **Step 4: Implement `backends/trilium/backend.py`**

```python
"""The Trilium Storage Backend (§5) over ETAPI."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from tinkertune.backends.interface import (REQUIRED_ROLES, Library, LibrarySpec, LinksDoc, LockInfo, PlanObserver,
                                           StorageBackend)
from tinkertune.backends.trilium import schema as S
from tinkertune.backends.trilium.etapi import EtapiClient, EtapiError, parse_version, read_token  # noqa: F401 (read_token re-exported)
from tinkertune.core import values as V
from tinkertune.core.features import Capability
from tinkertune.core.links import normalize_url
from tinkertune.core.plan import (AppendLink, Create, Op, OpResult, PlanReport, RejectLink, SetMemberships, SetStatus,
                                  SetSystemAttributes, SetSystemNote, SetView)
from tinkertune.core.records import LIBRARY_REF, Memberships, Record, Ref
from tinkertune.errors import BackendUnreachable, LockedError, NoLibraryError


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class TriliumBackend(StorageBackend):
    name = "trilium"
    MIN_VERSION = (0, 104, 0)
    CAPABILITIES = frozenset(Capability)

    def __init__(self, etapi_url: str, token: str, library_id: str | None, client: Any | None = None):
        self.c = client or EtapiClient(etapi_url, token)
        self.library_id = library_id
        self.version: str | None = None
        self.roles: dict[str, str] = {}
        self._identity: dict[str, tuple[str, str]] = {}     # note id → (type, identity)
        self._children: dict[str, dict[str, str]] | None = None   # parent id → {title: child id}

    # ── open ──
    def open(self) -> Library:
        info = self.c.app_info()
        self.version = info.get("appVersion")
        if parse_version(self.version) < self.MIN_VERSION:
            raise BackendUnreachable(f"Trilium {self.version} is below the minimum {'.'.join(map(str, self.MIN_VERSION))} "
                                     f"(dashboards and Preact render notes)")
        if not self.library_id:
            raise NoLibraryError("no library note id; run `tinkertune setup`")
        try:
            lib = self.c.get_note(self.library_id)
        except EtapiError as exc:
            raise NoLibraryError(f"library note {self.library_id} not found: {exc}") from exc
        if not any(a["name"] == S.LIBRARY_LABEL for a in self._owned(lib)):
            raise NoLibraryError(f"note {self.library_id} ({lib['title']}) is not labelled #{S.LIBRARY_LABEL}")
        self.roles = self._load_roles()
        missing = [r for r in REQUIRED_ROLES if r not in self.roles]
        if missing:
            raise NoLibraryError(f"library {lib['title']} is missing tool-owned notes {missing}; run `tinkertune setup --refresh-views`")
        return Library("trilium", self.library_id, lib["title"], self.CAPABILITIES, self.version, dict(self.roles))

    def _load_roles(self) -> dict[str, str]:
        roles: dict[str, str] = {}
        for n in self.c.search(f"#{S.ROLE_LABEL}", ancestor=self.library_id, fast=True):
            for a in self._owned(n):
                if a["name"] == S.ROLE_LABEL:
                    roles[a["value"]] = n["noteId"]
        for n in self.c.search(f"#template #{S.TYPE_LABEL}", ancestor=self.library_id, fast=True):
            for a in self._owned(n):
                if a["name"] == S.TYPE_LABEL:
                    roles[f"template:{a['value']}"] = n["noteId"]
        return roles

    # ── attribute helpers ──
    @staticmethod
    def _owned(note: dict) -> list[dict]:
        return sorted((a for a in note.get("attributes", []) if a.get("noteId") == note["noteId"]), key=lambda a: a.get("position", 0))

    @staticmethod
    def _labels(note: dict, name: str) -> list[dict]:
        return [a for a in TriliumBackend._owned(note) if a["type"] == "label" and a["name"] == name]

    @staticmethod
    def _relations(note: dict, name: str) -> list[dict]:
        return [a for a in TriliumBackend._owned(note) if a["type"] == "relation" and a["name"] == name]

    def _type_of(self, note: dict) -> str | None:
        for a in note.get("attributes", []):
            if a["type"] == "label" and a["name"] == S.TYPE_LABEL:
                return a["value"]
        return None

    def _set_label(self, note: dict, name: str, values: list[str]) -> bool:
        """Make the owned labels `name` exactly `values` (in order). Returns whether anything changed."""
        cur = self._labels(note, name)
        if [a["value"] for a in cur] == values:
            return False
        if len(cur) == 1 and len(values) == 1:
            self.c.patch_attribute(cur[0]["attributeId"], value=values[0])
            return True
        for a in cur:
            self.c.delete_attribute(a["attributeId"])
        for i, v in enumerate(values):
            self.c.create_attribute(note["noteId"], "label", name, v, position=(i + 1) * 10)
        return True

    def _set_relation(self, note: dict, name: str, targets: list[str]) -> bool:
        cur = self._relations(note, name)
        if [a["value"] for a in cur] == targets:
            return False
        for a in cur:                                    # a relation's value cannot be patched (plan decision 1)
            self.c.delete_attribute(a["attributeId"])
        for i, t in enumerate(targets):
            self.c.create_attribute(note["noteId"], "relation", name, t, position=(i + 1) * 10)
        return True

    # ── reads ──
    def _system_children(self) -> dict[str, dict[str, str]]:
        if self._children is None:
            out: dict[str, dict[str, str]] = {}
            for n in self.c.search(f"#{S.SYSTEM_LABEL}", ancestor=self.library_id, fast=True):
                for p in n.get("parentNoteIds", []):
                    out.setdefault(p, {})[n["title"]] = n["noteId"]
            self._children = out
        return self._children

    def _identity_of(self, note_id: str) -> tuple[str, str] | None:
        if note_id not in self._identity:
            try:
                n = self.c.get_note(note_id)
            except EtapiError:
                return None
            t = self._type_of(n)
            ident = self._labels(n, V.IDENTITY_LABEL)
            if t and ident:
                self._identity[note_id] = (t, ident[0]["value"])
            else:
                return None
        return self._identity[note_id]

    def _record(self, note: dict, type_: str) -> Record:
        attrs: dict[str, Any] = {}
        owned = self._owned(note)
        for name in dict.fromkeys(a["name"] for a in owned if a["type"] == "label"):
            d = V.attr_def(type_, name)
            if d is None:
                continue
            vals = [a["value"] for a in owned if a["type"] == "label" and a["name"] == name]
            attrs[name] = V.parse(d, vals if d.multi else vals[0])
        rels = {name: tuple(a["value"] for a in owned if a["type"] == "relation" and a["name"] == name) for name in V.RELATIONS[type_]}
        identity = attrs.get(V.IDENTITY_LABEL, note["title"])
        self._identity[note["noteId"]] = (type_, identity)
        mem = Memberships()
        if type_ in V.CONTENT_TYPES:
            def refs(name: str, allowed: tuple[str, ...]) -> tuple[Ref, ...]:
                out = []
                for tid in rels.get(name, ()):
                    ti = self._identity_of(tid)
                    if ti and ti[0] in allowed:
                        out.append(Ref(ti[0], ti[1]))
                return tuple(out)
            if type_ == "album":
                mem = Memberships(artists=refs("albumArtist", ("artist",)))
            else:
                album = refs("album", ("album",))
                mem = Memberships(album=album[0] if album else None, artists=refs("artist", ("artist",)),
                                  wanted_in=refs("wantedIn", ("source_container",)), playable_in=refs("playableIn", ("library_container",)),
                                  paired=refs("pairedContainer", ("source_container", "library_container")))
        return Record(type=type_, identity=identity, note_id=note["noteId"], title=note["title"], attributes=attrs, memberships=mem,
                      relations={k: v for k, v in rels.items() if type_ in V.CONFIG_TYPES},
                      system_children=dict(self._system_children().get(note["noteId"], {})) if type_ == "song" else {},
                      inheritable_labels=tuple(a["name"] for a in owned if a.get("isInheritable")),
                      has_template=bool(self._relations(note, "template")))

    def list(self, type_: str) -> list[Record]:
        notes = self.c.search(f"#{S.TYPE_LABEL}={type_} #!template", ancestor=self.library_id, fast=True)
        for n in notes:                                   # warm the identity cache before resolving relations
            ident = self._labels(n, V.IDENTITY_LABEL)
            if ident:
                self._identity[n["noteId"]] = (type_, ident[0]["value"])
        return sorted((self._record(n, type_) for n in notes), key=lambda r: (r.identity, r.note_id))

    def find(self, type_: str, identity: str) -> Record | None:
        notes = self.c.search(f"#{S.TYPE_LABEL}={type_} #!template #{V.IDENTITY_LABEL}={_q(identity)}", ancestor=self.library_id, fast=True)
        notes = [n for n in notes if [a["value"] for a in self._labels(n, V.IDENTITY_LABEL)] == [identity]]
        if not notes:
            return None
        notes.sort(key=lambda n: n["noteId"])
        return self._record(notes[0], type_)

    def read_links(self, record: Record) -> LinksDoc:
        cid = record.system_children.get("Links")
        if cid is None:
            return LinksDoc(False, [], "no Links note")
        try:
            data = json.loads(self.c.get_content(cid))
            return LinksDoc(True, list(data["links"]))
        except (ValueError, KeyError, TypeError) as exc:
            return LinksDoc(False, [], f"Links note does not parse as JSON: {exc}")

    # ── test hooks ──
    def parents_of(self, note_id: str) -> set[str]:
        return set(self.c.get_note(note_id)["parentNoteIds"])

    def read_system_note(self, ref: Ref, title: str) -> str | None:
        cid = self._system_child_id(self._resolve(ref, {}), title)
        return self.c.get_content(cid) if cid else None

    def corrupt_links(self, ref: Ref) -> None:
        self.c.put_content(self._system_child_id(self._resolve(ref, {}), "Links"), "{not json")

    # ── plan ──
    def _resolve(self, ref: Ref, known: dict[Ref, str]) -> str | None:
        if ref == LIBRARY_REF:
            return self.library_id
        if ref in known:
            return known[ref]
        r = self.find(ref.type, ref.identity)
        if r:
            known[ref] = r.note_id
        return r.note_id if r else None

    def _system_child_id(self, owner: str | None, title: str) -> str | None:
        if owner is None:
            return None
        if owner == self.library_id:
            return self.roles.get(S.WIDGET_TITLE_TO_ROLE.get(title, ""))
        return self._system_children().get(owner, {}).get(title)

    def describe(self, plan: list[Op]) -> PlanReport:
        return self._run(plan, {}, None, dry=True)

    def apply(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None = None) -> PlanReport:
        return self._run(plan, dict(known), observer, dry=False)

    def _run(self, plan: list[Op], known: dict[Ref, str], observer: PlanObserver | None, dry: bool) -> PlanReport:
        report: PlanReport = []
        created_in_dry: set[Ref] = set()
        for op in plan:
            if isinstance(op, Create):
                if op.ref in created_in_dry or (op.ref in known and dry):
                    r = OpResult(op, "existing", known.get(op.ref), "created earlier in this plan")
                elif self.find(op.ref.type, op.ref.identity):
                    r = OpResult(op, "existing", known.get(op.ref) or self._resolve(op.ref, known), "find() returned a note; nothing created")
                elif dry:
                    created_in_dry.add(op.ref)
                    r = OpResult(op, "created", None, "")
                else:
                    nid, children = self._create(op, known)
                    r = OpResult(op, "created", nid, "")
                    if observer:
                        observer.created(op, nid, children)
            elif isinstance(op, SetSystemAttributes):
                r = self._set_attributes(op, known, dry, zone=V.Zone.SYSTEM)
            elif isinstance(op, SetMemberships):
                r = self._set_memberships(op, known, dry)
            elif isinstance(op, SetSystemNote):
                r = self._set_system_note(op, known, dry)
            elif isinstance(op, SetStatus):
                r = self._set_status(op, known, dry)
            elif isinstance(op, (AppendLink, RejectLink)):
                r = self._link(op, known, dry)
            elif isinstance(op, SetView):
                r = OpResult(op, "unchanged", None, "views are refreshed by setup --refresh-views")
            else:  # pragma: no cover
                raise TypeError(op)
            report.append(r)
            if observer and not dry:
                observer.applied(r)
        return report

    def _create(self, op: Create, known: dict[Ref, str]) -> tuple[str, dict[str, str]]:
        home = self.roles[S.TYPE_COLLECTION[op.ref.type]]
        note, _ = self.c.create_note(home, op.title, "text", op.body)
        nid = note["noteId"]
        self.c.create_attribute(nid, "relation", "template", self.roles[f"template:{op.ref.type}"])
        attrs = V.canonical_attributes(op.ref.type, {**op.attributes, V.IDENTITY_LABEL: op.ref.identity})
        pos = 10
        for name, val in attrs.items():
            for v in (val if isinstance(val, list) else [val]):
                self.c.create_attribute(nid, "label", name, v, position=pos)
                pos += 10
        self._identity[nid] = (op.ref.type, op.ref.identity)
        known[op.ref] = nid
        children: dict[str, str] = {}
        for child in op.children:
            cn, _ = self.c.create_note(nid, child.title, "code" if child.mime == "application/json" else "text", child.content,
                                       mime=child.mime if child.mime != "text/html" else None)
            self.c.create_attribute(cn["noteId"], "label", S.SYSTEM_LABEL, "")
            self.c.create_attribute(cn["noteId"], "label", "archived", "")
            children[child.title] = cn["noteId"]
        if self._children is not None:
            self._children[nid] = dict(children)
        fresh = self.c.get_note(nid)
        self._render_memberships(fresh, op.ref.type, op.memberships, known, dry=False)
        return nid, children

    def _set_attributes(self, op: SetSystemAttributes, known: dict[Ref, str], dry: bool, zone: V.Zone) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        note = self.c.get_note(nid)
        desired = V.canonical_attributes(op.ref.type, {k: v for k, v in op.attributes.items() if V.attr_def(op.ref.type, k).zone is zone})
        current_names = {a["name"] for a in self._owned(note) if a["type"] == "label" and (d := V.attr_def(op.ref.type, a["name"])) and d.zone is zone}
        changed = []
        for name in sorted(current_names | set(desired)):
            want = desired.get(name)
            want_list = want if isinstance(want, list) else ([want] if want is not None else [])
            if [a["value"] for a in self._labels(note, name)] != want_list:
                changed.append(name)
                if not dry:
                    self._set_label(note, name, want_list)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _render_memberships(self, note: dict, type_: str, m: Memberships, known: dict[Ref, str], dry: bool) -> list[str]:
        changed: list[str] = []
        by_rel = {"albumArtist": m.artists} if type_ == "album" else m.by_relation()
        for rel, refs in by_rel.items():
            if rel not in V.RELATIONS[type_]:
                continue
            want = [t for t in (self._resolve(r, known) for r in refs) if t]
            if [a["value"] for a in self._relations(note, rel)] != want:
                changed.append(rel)
                if not dry:
                    self._set_relation(note, rel, want)
        if type_ == "song":                                    # clones: a deliberate second copy of membership (§5.1)
            home = self.roles["songs"]
            targets = [t for rel in ("album", "artist", "wantedIn", "playableIn") for r in by_rel.get(rel, ())
                       if (t := self._resolve(r, known))]
            want_parents = [home] + list(dict.fromkeys(targets))
            current = list(note["parentNoteIds"])
            for p in want_parents:                              # additions first
                if p not in current:
                    changed.append("branch+")
                    if not dry:
                        self.c.create_branch(note["noteId"], p)
                    current.append(p)
            for p in [x for x in current if x not in want_parents and x != home]:   # then removals
                if len(current) == 1:
                    raise RuntimeError(f"refusing to remove the last branch of {note['noteId']}")
                changed.append("branch-")
                if not dry:
                    for bid in self.c.get_note(note["noteId"])["parentBranchIds"]:
                        if self.c.get_branch(bid)["parentNoteId"] == p:
                            self.c.delete_branch(bid)
                current.remove(p)
            if home not in note["parentNoteIds"] and not any(x == "branch+" for x in changed) and len(note["parentNoteIds"]) == 0:
                raise RuntimeError(f"refusing to remove the last branch of {note['noteId']}")
        return changed

    def _set_memberships(self, op: SetMemberships, known: dict[Ref, str], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        changed = self._render_memberships(self.c.get_note(nid), op.ref.type, op.memberships, known, dry)
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(dict.fromkeys(changed)))

    def _set_system_note(self, op: SetSystemNote, known: dict[Ref, str], dry: bool) -> OpResult:
        owner = self._resolve(op.ref, known)
        if owner is None:
            return OpResult(op, "refused", None, f"no owner note for {op.ref}")
        cid = self._system_child_id(owner, op.title)
        if cid is None:
            if not dry:
                n, _ = self.c.create_note(owner, op.title, "code" if op.mime == "application/json" else "text", op.content,
                                          mime=op.mime if op.mime != "text/html" else None)
                self.c.create_attribute(n["noteId"], "label", S.SYSTEM_LABEL, "")
                if op.ref != LIBRARY_REF:
                    self.c.create_attribute(n["noteId"], "label", "archived", "")
                if self._children is not None:
                    self._children.setdefault(owner, {})[op.title] = n["noteId"]
                cid = n["noteId"]
            return OpResult(op, "created", cid, "")
        if self.c.get_content(cid) == op.content:
            return OpResult(op, "unchanged", cid, "")
        if not dry:
            self.c.put_content(cid, op.content)
        return OpResult(op, "updated", cid, "")

    def _set_status(self, op: SetStatus, known: dict[Ref, str], dry: bool) -> OpResult:
        nid = self._resolve(op.ref, known)
        if nid is None:
            return OpResult(op, "refused", None, f"no {op.ref.type} with identity {op.ref.identity}")
        note = self.c.get_note(nid)
        changed = []
        for name, val in V.canonical_attributes(op.ref.type, {"status": op.status, **op.extra}).items():
            if [a["value"] for a in self._labels(note, name)] != [val]:
                changed.append(name)
                if not dry:
                    self._set_label(note, name, [val])
        return OpResult(op, "updated" if changed else "unchanged", nid, ", ".join(changed))

    def _link(self, op: AppendLink | RejectLink, known: dict[Ref, str], dry: bool) -> OpResult:
        owner = self._resolve(op.ref, known)
        cid = self._system_child_id(owner, "Links")
        if cid is None:
            return OpResult(op, "refused", None, f"no Links note for {op.ref.type} {op.ref.identity}")
        try:
            data = json.loads(self.c.get_content(cid))
            links = data["links"]
        except (ValueError, KeyError, TypeError) as exc:
            return OpResult(op, "refused", cid, f"Links note does not parse as JSON ({exc}); refusing to overwrite it")
        if isinstance(op, AppendLink):
            key = normalize_url(op.link["url"])
            if any(normalize_url(l.get("url", "")) == key for l in links):
                return OpResult(op, "unchanged", cid, "already recorded")
            links.append(dict(op.link))
        else:
            key = normalize_url(op.url)
            hits = [l for l in links if normalize_url(l.get("url", "")) == key]
            if not hits:
                return OpResult(op, "refused", cid, f"no link with url {op.url}")
            if all(l.get("status") == "rejected" and l.get("rejected_reason") == op.reason for l in hits):
                return OpResult(op, "unchanged", cid, "already rejected")
            for l in hits:
                l["status"], l["rejected_reason"] = "rejected", op.reason
        if not dry:
            self.c.put_content(cid, json.dumps(data, indent=2, ensure_ascii=False))
        return OpResult(op, "updated", cid, "")

    # ── lock ──
    def _lock_label(self) -> tuple[dict | None, LockInfo | None]:
        lib = self.c.get_note(self.library_id)
        cur = self._labels(lib, S.LOCK_LABEL)
        if not cur:
            return None, None
        holder, _, exp = cur[0]["value"].partition("|")
        return cur[0], LockInfo(holder, exp)

    def lock(self, holder: str, ttl_seconds: int) -> LockInfo:
        attr, cur = self._lock_label()
        if cur and cur.holder != holder and cur.expires_at > _iso(_now()):
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}; `tinkertune unlock --force` clears a stale lock")
        info = LockInfo(holder, _iso(_now() + timedelta(seconds=ttl_seconds)))
        value = f"{info.holder}|{info.expires_at}"
        if attr:
            self.c.patch_attribute(attr["attributeId"], value=value)
        else:
            self.c.create_attribute(self.library_id, "label", S.LOCK_LABEL, value)
        return info

    def unlock(self, holder: str, force: bool = False) -> None:
        attr, cur = self._lock_label()
        if cur is None:
            return
        if cur.holder != holder and not force:
            raise LockedError(f"library is locked by {cur.holder} until {cur.expires_at}")
        self.c.delete_attribute(attr["attributeId"])

    def lock_status(self) -> LockInfo | None:
        return self._lock_label()[1]

    # ── config ──
    def create_config(self, type_: str, title: str, attributes: dict[str, Any], relations: dict[str, str]) -> str:
        note, _ = self.c.create_note(self.roles[S.TYPE_COLLECTION[type_]], title, "text", "")
        nid = note["noteId"]
        self.c.create_attribute(nid, "relation", "template", self.roles[f"template:{type_}"])
        pos = 10
        for name, val in V.canonical_attributes(type_, attributes).items():
            for v in (val if isinstance(val, list) else [val]):
                self.c.create_attribute(nid, "label", name, v, position=pos)
                pos += 10
        for rel, target in relations.items():
            self.c.create_attribute(nid, "relation", rel, target)
        return nid

    # setup() and refresh_views() live in views.py (Task 11)
    def setup(self, spec: LibrarySpec) -> Library:
        from tinkertune.backends.trilium.views import setup_library
        self.library_id = setup_library(self, spec)
        self._children = None
        return self.open()

    def refresh_views(self) -> list[str]:
        from tinkertune.backends.trilium.views import refresh
        return refresh(self)
```

- [ ] **Step 5: Write a minimal `views.py` so the conformance suite can run (Task 11 completes it)**

`src/tinkertune/backends/trilium/views.py` — in this task only `setup_library(backend, spec) -> library_id` and `refresh(backend) -> list[str]` are needed; Task 11 adds the widgets' JSX and the refresh of every label. Implement `setup_library` now fully for the tree (it is what Task 11 extends):

```python
"""Setup and view refresh for the Trilium library tree (§5.1, §5.3). Idempotent: every tool-owned note
is found by its #tinkertuneRole label (templates by #template #tinkertuneType) before it is created."""
from __future__ import annotations

from importlib import resources

from tinkertune.backends.interface import LibrarySpec
from tinkertune.backends.trilium import schema as S


def _ensure_label(b, note: dict, name: str, value: str) -> bool:
    return b._set_label(note, name, [value])


def _ensure_relation(b, note: dict, name: str, target: str) -> bool:
    return b._set_relation(note, name, [target])


def _ensure_note(b, roles: dict[str, str], role: str, title: str, parent_id: str, type_: str, labels: dict[str, str],
                 content: str = "", collapsed: bool = False, mime: str | None = None) -> str:
    if role in roles:
        return roles[role]
    note, _ = b.c.create_note(parent_id, title, type_, content, mime=mime, is_expanded=not collapsed)
    b.c.create_attribute(note["noteId"], "label", S.ROLE_LABEL, role)
    for name, value in labels.items():
        b.c.create_attribute(note["noteId"], "label", name, value)
    roles[role] = note["noteId"]
    return note["noteId"]


def _ensure_template(b, roles: dict[str, str], type_: str, adapters: tuple[str, ...]) -> str:
    role = f"template:{type_}"
    if role in roles:
        return roles[role]
    note, _ = b.c.create_note(roles["templates"], S.TEMPLATE_TITLES[type_], "text", "")
    for kind, name, value in S.template_attributes(type_, adapters):
        b.c.create_attribute(note["noteId"], kind, name, value)
    roles[role] = note["noteId"]
    return note["noteId"]


def setup_library(b, spec: LibrarySpec) -> str:
    if b.library_id is None:
        if not spec.parent_id:
            raise ValueError("setup needs a parent note id to create the library under")
        note, _ = b.c.create_note(spec.parent_id, spec.title, "book", "")
        b.library_id = note["noteId"]
    lib = b.c.get_note(b.library_id)
    _ensure_label(b, lib, S.LIBRARY_LABEL, "")
    _ensure_label(b, lib, "viewType", "dashboard")
    roles = b._load_roles()
    for role, (title, parent_role, type_, labels) in S.COLLECTION_ROLES.items():
        parent = b.library_id if parent_role is None else roles[parent_role]
        _ensure_note(b, roles, role, title, parent, type_, labels, collapsed=role in S.COLLAPSED_ROLES)
    for t in S.TEMPLATE_TITLES:
        _ensure_template(b, roles, t, spec.adapters)
    for t, coll in S.TYPE_COLLECTION.items():             # new notes the owner creates in a collection get the template
        _ensure_relation(b, b.c.get_note(roles[coll]), "child:template", roles[f"template:{t}"])
    for role, (title, jsx) in S.RENDER_WIDGETS.items():
        rid = _ensure_note(b, roles, role, title, b.library_id, "render", {S.SYSTEM_LABEL: ""})
        code_role = role + ":jsx"
        src = resources.files("tinkertune.backends.trilium").joinpath("widgets", jsx).read_text(encoding="utf-8")
        cid = _ensure_note(b, roles, code_role, f"{title}.jsx", rid, "code", {S.SYSTEM_LABEL: ""}, content=src, mime="text/jsx")
        _ensure_relation(b, b.c.get_note(rid), "renderNote", cid)
    for role, title in S.TEXT_WIDGETS.items():
        _ensure_note(b, roles, role, title, b.library_id, "text", {S.SYSTEM_LABEL: ""}, content="<p>Run <code>tinkertune sync</code>.</p>")
    b.roles = roles
    return b.library_id


def refresh(b) -> list[str]:
    """Recreate tool-owned labels (never notes the owner arranged); return the roles touched."""
    touched: list[str] = []
    roles = b._load_roles()
    for role, (title, parent_role, type_, labels) in S.COLLECTION_ROLES.items():
        if role not in roles:
            continue
        note = b.c.get_note(roles[role])
        for name, value in labels.items():
            if _ensure_label(b, note, name, value):
                touched.append(role)
    for role, (title, jsx) in S.RENDER_WIDGETS.items():
        if role in roles and role + ":jsx" in roles:
            src = resources.files("tinkertune.backends.trilium").joinpath("widgets", jsx).read_text(encoding="utf-8")
            if b.c.get_content(roles[role + ":jsx"]) != src:
                b.c.put_content(roles[role + ":jsx"], src)
                touched.append(role)
            if _ensure_relation(b, b.c.get_note(roles[role]), "renderNote", roles[role + ":jsx"]):
                touched.append(role)
    return sorted(set(touched))
```

For this task create the three widget files with the one-line placeholder `export default function() { return <p>pending</p>; }` so `setup_library` can read them; Task 11 writes the real components.

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_trilium_backend.py tests/conformance -v`
Expected: PASS for Fake and Trilium-over-FakeEtapi; `test_trilium_live.py` reports SKIPPED with the reason `TINKERTUNE_TEST_ETAPI_URL not set`.

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/backends/trilium tests/fake_etapi.py tests/test_trilium_backend.py tests/conformance
git commit -m "feat(trilium): storage backend over ETAPI with clones, system notes, links and the lock label

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 11: Dashboard widgets and the view refresh

**Files:**
- Create: `src/tinkertune/backends/trilium/widgets/burn-down.jsx`, `next-up.jsx`, `bundles.jsx`
- Modify: `src/tinkertune/backends/trilium/views.py` (quick-links content), `docs/TRILIUM.md` (new: the live checklist)
- Test: `tests/test_views.py`

**Interfaces:**
- Produces: `views.quick_links_html(roles) -> str`; the three JSX components; `docs/TRILIUM.md`.
- Widgets read only labels the schema carries (§5.3): `tier`, `status`, `score`, `title`, `artistNames`, `queuedTracks`, `albumName`, through `api.searchForNotes` and `note.getLabelValue`.

- [ ] **Step 1: Write the failing tests**

`tests/test_views.py`:
```python
from importlib import resources
import pytest
from tinkertune.backends.trilium import views
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.interface import LibrarySpec
from tests.fake_etapi import FakeEtapi


@pytest.mark.parametrize("name,labels", [("burn-down.jsx", ("tier", "status")), ("next-up.jsx", ("tier", "score", "status")),
                                         ("bundles.jsx", ("queuedTracks", "albumName"))])
def test_widgets_read_only_schema_labels(name, labels):
    src = resources.files("tinkertune.backends.trilium").joinpath("widgets", name).read_text()
    assert "export default function" in src and "api.searchForNotes" in src
    for l in labels:
        assert l in src
    assert "pending" not in src


def test_setup_is_idempotent_and_refresh_restores_labels():
    etapi = FakeEtapi()
    parent, _ = etapi.create_note("root", "P", "text")
    b = TriliumBackend("http://fake/etapi", "t", None, client=etapi)
    lib = b.setup(LibrarySpec("L", parent["noteId"]))
    n_notes = len(etapi.notes)
    b.setup(LibrarySpec("L", parent["noteId"]))
    assert len(etapi.notes) == n_notes, "second setup creates nothing"
    songs = etapi.get_note(lib.roles["songs"])
    for a in [a for a in songs["attributes"] if a["name"] == "viewType"]:
        etapi.delete_attribute(a["attributeId"])
    assert b.refresh_views() == ["songs"]
    assert [a["value"] for a in etapi.get_note(lib.roles["songs"])["attributes"] if a["name"] == "viewType"] == ["table"]
    pipeline = etapi.get_note(lib.roles["pipeline"])
    labels = {a["name"]: a["value"] for a in pipeline["attributes"]}
    assert pipeline["type"] == "search" and labels["viewType"] == "board" and labels["board:groupBy"] == "status"
    assert labels["searchString"] == "#tinkertuneType=song #!template"
    render = etapi.get_note(lib.roles["widget:burnDown"])
    assert render["type"] == "render" and any(a["name"] == "renderNote" for a in render["attributes"])
    assert etapi.notes[lib.roles["widget:burnDown:jsx"]]["mime"] == "text/jsx"


def test_quick_links_html_names_every_surface():
    html = views.quick_links_html({"songs": "s1", "pipeline": "p1", "albums": "a1", "artists": "r1", "sourceContainers": "c1", "libraryContainers": "l1"})
    for nid, title in (("s1", "Songs"), ("p1", "Pipeline"), ("a1", "Albums"), ("r1", "Artists")):
        assert f'href="#root/{nid}"' in html and title in html
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_views.py -v` → FAIL (placeholder JSX contains `pending`; `quick_links_html` missing).

- [ ] **Step 3: Write the widgets**

All three follow the same shape: a Preact component that searches with the frontend API on mount and renders a small table. `api.searchForNotes(query)` returns note objects whose `getLabelValue(name)` / `getLabelValues(name)` read labels; `api.createLink(noteId, {title})` is not needed, a plain `<a href={`#root/${note.noteId}`}>` works.

`burn-down.jsx`:
```jsx
import { useEffect, useState } from "preact/hooks";

const TIERS = ["A", "B", "C", "D"];
const STATES = ["missing", "sourced", "acquired", "imported", "playable", "unavailable"];

export default function BurnDown() {
    const [rows, setRows] = useState(null);
    useEffect(() => {
        api.searchForNotes("#tinkertuneType=song #!template").then(notes => {
            const counts = {};
            for (const t of TIERS) counts[t] = Object.fromEntries(STATES.map(s => [s, 0]));
            for (const n of notes) {
                const tier = n.getLabelValue("tier"); const status = n.getLabelValue("status") || "missing";
                if (counts[tier] && counts[tier][status] !== undefined) counts[tier][status]++;
            }
            setRows(counts);
        });
    }, []);
    if (!rows) return <p>Loading burn-down…</p>;
    const total = s => TIERS.reduce((a, t) => a + rows[t][s], 0);
    return (
        <table class="table table-sm">
            <thead><tr><th>Tier</th>{STATES.map(s => <th>{s}</th>)}</tr></thead>
            <tbody>
                {TIERS.map(t => <tr><td>{t}</td>{STATES.map(s => <td>{rows[t][s]}</td>)}</tr>)}
                <tr><th>all</th>{STATES.map(s => <th>{total(s)}</th>)}</tr>
            </tbody>
        </table>
    );
}
```

`next-up.jsx`:
```jsx
import { useEffect, useState } from "preact/hooks";

const ORDER = { A: 0, B: 1, C: 2, D: 3 };

export default function NextUp() {
    const [songs, setSongs] = useState(null);
    useEffect(() => {
        api.searchForNotes("#tinkertuneType=song #!template #status=missing #!exclude").then(notes => {
            const rows = notes.map(n => ({
                id: n.noteId, title: n.title, tier: n.getLabelValue("tier") || "D",
                score: Number(n.getLabelValue("score") || 0), isrc: n.getLabelValue("isrc") || "~",
                artists: (n.getLabelValues("artistNames") || []).join(", ")
            }));
            rows.sort((a, b) => (ORDER[a.tier] - ORDER[b.tier]) || (b.score - a.score) || a.isrc.localeCompare(b.isrc));
            setSongs(rows.slice(0, 15));
        });
    }, []);
    if (!songs) return <p>Loading queue…</p>;
    if (!songs.length) return <p>Nothing missing. Run <code>tinkertune sync</code> after a fetch.</p>;
    return (
        <ol>
            {songs.map(s => <li><b>{s.tier} {s.score}</b> <a href={`#root/${s.id}`}>{s.title}</a> <small>{s.artists}</small></li>)}
        </ol>
    );
}
```

`bundles.jsx`:
```jsx
import { useEffect, useState } from "preact/hooks";

export default function Bundles() {
    const [albums, setAlbums] = useState(null);
    useEffect(() => {
        api.searchForNotes("#tinkertuneType=album #!template #queuedTracks>=2").then(notes => {
            const rows = notes.map(n => ({ id: n.noteId, name: n.getLabelValue("albumName") || n.title,
                                           queued: Number(n.getLabelValue("queuedTracks") || 0), known: Number(n.getLabelValue("knownTracks") || 0) }));
            rows.sort((a, b) => b.queued - a.queued || a.name.localeCompare(b.name));
            setAlbums(rows.slice(0, 15));
        });
    }, []);
    if (!albums) return <p>Loading bundles…</p>;
    if (!albums.length) return <p>No release covers more than one queued track.</p>;
    return (
        <table class="table table-sm">
            <thead><tr><th>Queued</th><th>Release</th><th>Known tracks</th></tr></thead>
            <tbody>{albums.map(a => <tr><td>{a.queued}</td><td><a href={`#root/${a.id}`}>{a.name}</a></td><td>{a.known}</td></tr>)}</tbody>
        </table>
    );
}
```

Add to `views.py`:
```python
def quick_links_html(roles: dict[str, str]) -> str:
    items = [("songs", "Songs"), ("pipeline", "Pipeline"), ("albums", "Albums"), ("artists", "Artists"),
             ("sourceContainers", "Source Containers"), ("libraryContainers", "Library Containers"), ("config", "TINKERTUNE configuration")]
    lis = "".join(f'<li><a href="#root/{roles[r]}">{t}</a></li>' for r, t in items if r in roles)
    return f"<ul>{lis}</ul>"
```
and in `setup_library`, after the text widgets are ensured, write the quick links: `b.c.put_content(roles["widget:quickLinks"], quick_links_html(roles))`; in `refresh`, do the same when the content differs (append `"widget:quickLinks"` to `touched`).

`docs/TRILIUM.md` — the manual live checklist (the only part of the dashboard the tests cannot prove): 1) create an ETAPI token (Options → ETAPI), store it at `~/.config/tinkertune/etapi-token`; 2) `tinkertune setup --parent <noteId> --etapi-url http://127.0.0.1:37840/etapi`; 3) open the library note: it must show the dashboard with six widgets; the three render widgets must display "Loading…" then a table (if a widget shows a JSX error, the fix goes in `widgets/*.jsx`; `tinkertune setup --refresh-views` pushes it); 4) arrange widget layout and table columns once; 5) run `tinkertune setup --refresh-views` and confirm the arrangement survived; 6) drag a card on the Pipeline board and confirm `validate` reports an illegal edge when the drag was not an owner edge.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_views.py tests/conformance -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/backends/trilium docs/TRILIUM.md tests/test_views.py
git commit -m "feat(trilium): dashboard widgets, quick links and the view refresh

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase B — Providers

### Task 12: Provider Adapter Interface, snapshots and the token bucket

**Files:**
- Create: `src/tinkertune/providers/__init__.py`, `src/tinkertune/providers/interface.py`, `src/tinkertune/providers/snapshot.py`, `src/tinkertune/providers/ratelimit.py`, `tests/fixtures/spotify/*` (copied), `tests/fixtures/providers.py`
- Test: `tests/test_providers_interface.py`, `tests/test_snapshot.py`, `tests/test_ratelimit.py`

**Interfaces:**
- Produces: everything under `providers/interface.py` in *Shared interfaces*, plus `NotSupported(ProviderError)`, `SIGNAL_NAMES = ("top-long", "top-medium", "top-short", "saved", "recent")`, `snapshot.write_snapshot(path, source, records, extra_meta=None) -> meta`, `snapshot.read_snapshot(path) -> (meta, records)`, `snapshot.content_hash(records)`, `ratelimit.TokenBucket(per_min, clock, sleep)` with `wait()`, `halve()`, `count`.

- [ ] **Step 1: Copy the fixtures and port the two modules**

```bash
cp -r ~/src/tunetracker/tests/fixtures/spotify tests/fixtures/spotify
cp ~/src/tunetracker/bin/lib/snapshot.py src/tinkertune/providers/snapshot.py
cp ~/src/tunetracker/bin/lib/ratelimit.py src/tinkertune/providers/ratelimit.py
cp ~/src/tunetracker/tests/test_spotify.py /tmp/claude-1000/-home-it-src-tunetracker/b71dfefd-84f4-4aae-b0e8-fb3b1f6cac4b/scratchpad/old_test_spotify.py   # reference for Task 13
```
Edits: in `snapshot.py` replace `from lib.atomic import atomic_write_text` with `from tinkertune.state.atomic import atomic_write_text`. In `ratelimit.py` add a request counter and the halving rule:
```python
    # inside __init__
        self.count = 0
    # inside wait(), right before `self._stamps.append(now)`:
                self.count += 1
    def halve(self) -> None:
        """§7.3: after a 429 the bucket is halved for the rest of the run."""
        if self.per_min:
            self.per_min = max(1, self.per_min // 2)
```

- [ ] **Step 2: Write the failing tests**

`tests/test_ratelimit.py`:
```python
from tinkertune.providers.ratelimit import TokenBucket


def test_never_more_than_per_min_in_any_sliding_minute():
    t = [0.0]
    slept = []
    b = TokenBucket(5, clock=lambda: t[0], sleep=lambda s: (slept.append(s), t.__setitem__(0, t[0] + s)))
    stamps = []
    for _ in range(23):
        b.wait()
        stamps.append(t[0])
        t[0] += 1.0
    for i, s in enumerate(stamps):
        assert sum(1 for x in stamps if s - 60 < x <= s) <= 5
    assert b.count == 23 and slept


def test_halve_and_none():
    b = TokenBucket(30)
    b.halve(); b.halve()
    assert b.per_min == 7
    b.halve(); b.halve(); b.halve()
    assert b.per_min == 1
    assert TokenBucket(None).wait() == 0.0
```

`tests/test_snapshot.py`:
```python
import json
from tinkertune.providers.snapshot import content_hash, read_snapshot, write_snapshot


def test_hash_excludes_timestamp_and_round_trips(tmp_path):
    recs = [{"b": 1, "a": "x"}]
    p = tmp_path / "s.json"
    m1 = write_snapshot(p, "spotify:playlist:1", recs, fetched_at="2026-01-01T00:00:00Z", extra_meta={"role": "source"})
    m2 = write_snapshot(p, "spotify:playlist:1", recs, fetched_at="2026-01-02T00:00:00Z")
    assert m1["content_hash"] == m2["content_hash"] == content_hash(recs) and m1["role"] == "source"
    meta, out = read_snapshot(p)
    assert out == recs and meta["fetched_at"] == "2026-01-02T00:00:00Z"
    assert p.read_text().endswith("\n") and json.loads(p.read_text())["_meta"]["schema"] == 1
```

`tests/test_providers_interface.py`:
```python
import pytest
from tinkertune.config.records import ProviderConfig
from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot, load_adapter
from tinkertune.errors import ProviderError, UsageError

PCFG = ProviderConfig(note_id="n", name="stub", adapter="stub", roles=("library",), nouns=("shelf",))


class Stub(Adapter):
    CAPS = AdapterCapabilities(roles=frozenset({"library"}), nouns=frozenset({"shelf"}), signals=frozenset(), writable_membership=False)
    def describe(self): return self.CAPS
    def _list_containers(self, noun): return [ContainerInfo("c1", "Shelf", 1)]
    def _fetch_container(self, noun, cid):
        return Snapshot(self.provider.name, noun, cid, "Shelf", [CanonicalRecord("stub", "1", None, "Song", [{"name": "A", "provider_artist_id": None}],
                                                                                  None, 1000, None, 1, "/x.aiff", "aiff", 120.0, "Am")], {})
    def fetch_signals(self, skip=frozenset()): return {}


def test_role_and_noun_are_checked():
    with pytest.raises(UsageError):
        Stub(PCFG, "source")
    a = Stub(PCFG, "library")
    with pytest.raises(UsageError):
        a.fetch_container("playlist", "c1")
    snap = a.fetch_container("shelf", "c1")
    assert snap.name == "Shelf" and snap.records[0].to_dict()["key"] == "Am"
    with pytest.raises(ProviderError):
        a.set_members("shelf", "c1", ["1"])


def test_canonical_record_keys_are_always_present():
    d = CanonicalRecord("p", "1", None, "T", [], None, None, None, None).to_dict()
    assert set(d) == {"provider", "provider_item_id", "isrc", "title", "artists", "album", "duration_ms", "added_at", "position",
                      "local_path", "filetype", "bpm", "key"}
    assert CanonicalRecord.from_dict(d) == CanonicalRecord("p", "1", None, "T", [], None, None, None, None)


def test_load_adapter_registry():
    with pytest.raises(UsageError):
        load_adapter(ProviderConfig("n", "x", "nope", ("source",), ()), "source")
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_ratelimit.py tests/test_snapshot.py tests/test_providers_interface.py -v` → FAIL (`interface` missing; `halve` missing).

- [ ] **Step 4: Implement `providers/interface.py`**

Start from `~/src/tunetracker/bin/adapters/base.py` (keep `CanonicalRecord`, `CANONICAL_KEYS`, the noun check) and reshape:
```python
"""The Provider Adapter Interface (§7). Adapters are the only provider-aware code."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from tinkertune.config.records import ProviderConfig
from tinkertune.errors import ProviderError, UsageError

SIGNAL_NAMES = ("top-long", "top-medium", "top-short", "saved", "recent")          # snapshot file names
SIGNALS = ("top_tracks", "saved", "recently_played", "container_recency", "artist_affinity")   # capability names (§7.1)


class NotSupported(ProviderError):
    """set_members on an adapter without writable_membership (exit 9 inside the adapter, 2 at the command)."""


@dataclass(frozen=True)
class AdapterCapabilities:
    roles: frozenset[str]
    nouns: frozenset[str]
    signals: frozenset[str]
    writable_membership: bool


@dataclass(frozen=True)
class ContainerInfo:
    container_id: str
    name: str
    item_count: int | None = None
    parent_id: str | None = None


@dataclass
class CanonicalRecord:
    provider: str
    provider_item_id: str
    isrc: str | None
    title: str
    artists: list[dict[str, Any]]
    album: dict[str, Any] | None
    duration_ms: int | None
    added_at: str | None
    position: int | None
    local_path: str | None = None
    filetype: str | None = None
    bpm: float | None = None
    key: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CanonicalRecord":
        missing = [k for k in CANONICAL_KEYS if k not in d]
        if missing:
            raise ValueError(f"canonical record missing keys: {', '.join(missing)}")
        return cls(**{k: d[k] for k in CANONICAL_KEYS})


CANONICAL_KEYS: tuple[str, ...] = tuple(f.name for f in fields(CanonicalRecord))


@dataclass
class Snapshot:
    provider: str
    noun: str
    container_id: str
    name: str
    records: list[CanonicalRecord]
    meta: dict[str, Any] = field(default_factory=dict)


class Adapter(ABC):
    def __init__(self, provider: ProviderConfig, role: str):
        caps = self.describe()
        if role not in caps.roles:
            raise UsageError(f"adapter {provider.adapter!r} cannot play role {role!r} (plays: {', '.join(sorted(caps.roles))})")
        if role not in provider.roles:
            raise UsageError(f"provider {provider.name!r} does not declare role {role!r}")
        self.provider = provider
        self.role = role
        self.request_count = 0

    @abstractmethod
    def describe(self) -> AdapterCapabilities: ...

    def _check_noun(self, noun: str) -> None:
        if noun not in self.describe().nouns:
            raise UsageError(f"adapter {self.provider.adapter!r} has no container noun {noun!r}")

    def list_containers(self, noun: str) -> list[ContainerInfo]:
        self._check_noun(noun)
        return self._list_containers(noun)

    def describe_container(self, noun: str, container_id: str) -> ContainerInfo | None:
        self._check_noun(noun)
        for c in self._list_containers(noun):
            if c.container_id == container_id:
                return c
        return None

    def fetch_container(self, noun: str, container_id: str) -> Snapshot:
        self._check_noun(noun)
        return self._fetch_container(noun, container_id)

    @abstractmethod
    def _list_containers(self, noun: str) -> list[ContainerInfo]: ...

    @abstractmethod
    def _fetch_container(self, noun: str, container_id: str) -> Snapshot: ...

    @abstractmethod
    def fetch_signals(self, skip: frozenset[str] = frozenset()) -> dict[str, list[CanonicalRecord]]: ...

    def set_members(self, noun: str, container_id: str, track_ids: list[str]) -> None:
        raise NotSupported(f"provider {self.provider.name!r} cannot set container members")


def load_adapter(provider: ProviderConfig, role: str) -> Adapter:
    if provider.adapter == "spotify":
        from tinkertune.providers.spotify import create
    elif provider.adapter == "mixxx":
        from tinkertune.providers.mixxx import create
    else:
        raise UsageError(f"unknown adapter {provider.adapter!r}; known: spotify, mixxx")
    return create(provider, role)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_ratelimit.py tests/test_snapshot.py tests/test_providers_interface.py -v` → PASS.

- [ ] **Step 6: Commit**

```bash
git add src/tinkertune/providers tests/fixtures/spotify tests/test_ratelimit.py tests/test_snapshot.py tests/test_providers_interface.py
git commit -m "feat(providers): adapter interface, canonical record, snapshots and the token bucket

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 13: Spotify adapter (faithful port with the §7.3 rate limit)

**Files:**
- Create: `src/tinkertune/providers/spotify.py`
- Test: `tests/test_spotify.py`

**Interfaces:**
- Produces: `SpotifyAdapter(provider, role, session=None, cred_path=None, bucket=None, sleep=time.sleep)`, `create(provider, role)`, `ENV_CRED = "TINKERTUNE_SPOTIFY_CREDENTIAL"`. Declares roles `{source}`, nouns `{playlist}`, all five signals, `writable_membership=False`.

- [ ] **Step 1: Port the adapter**

Copy `~/src/tunetracker/bin/adapters/spotify.py` to `src/tinkertune/providers/spotify.py` and apply these edits:
1. Imports: `from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot`; `from tinkertune.config.records import ProviderConfig`; `from tinkertune.providers.ratelimit import TokenBucket`; `from tinkertune.errors import ProviderError`. Every `ConfigError` becomes `ProviderError`; `ContainerDescriptor` becomes `ContainerInfo` (same positional fields).
2. `ENV_CRED = "TINKERTUNE_SPOTIFY_CREDENTIAL"`; the credential path is `cred_path or env or Path(provider.credential_file).expanduser()` (there is no `@` syntax any more).
3. Add `CAPS = AdapterCapabilities(roles=frozenset({"source"}), nouns=frozenset({"playlist"}), signals=frozenset(SIGNALS), writable_membership=False)` and `def describe(self): return self.CAPS`; delete the class attribute `nouns`.
4. `self.bucket = bucket or TokenBucket(provider.rate_limit_per_minute)` (default 30 comes from `ProviderConfig`).
5. In `_get`, after `self.bucket.wait()` increment `self.request_count`; on a 429: `self._sleep(delay); self.bucket.halve(); continue` (the halving is new).
6. `_fetch_container` returns `Snapshot(self.provider.name, noun, container_id, name, records, meta)` where `name` comes from `self._describe_container(noun, container_id)` (one extra request, counted) and `meta = {"item_count": len(raw), "episodes_skipped": episodes, "local_files_skipped": local, "requests": self.request_count}`; `self.last_meta` is dropped.
7. `fetch_signals` is unchanged (it reads `self.describe().signals` instead of `self.pcfg.signals`).
8. `create(provider, role)` returns `SpotifyAdapter(provider, role)`.

- [ ] **Step 2: Write the tests**

Port `/tmp/…/old_test_spotify.py` to `tests/test_spotify.py`: keep every test that maps a playlist item, skips episodes and local files, paginates, refreshes the token and reads the signals (they use `tests/fixtures/spotify/*.json` with a fake session). Replace `ProviderConfig(...)` construction with `ProviderConfig(note_id="n", name="spotify", adapter="spotify", roles=("source",), nouns=("playlist",), credential_file=str(cred), rate_limit_per_minute=30)`. Then add the rate-limit assertions:

```python
def test_bucket_never_exceeds_the_configured_rate_in_any_sliding_minute(tmp_path, fixtures):
    """§7.3: the configured value is the limit; a 429 halves the bucket for the rest of the run."""
    t = [0.0]
    stamps = []

    class S:
        def post(self, url, **kw):
            stamps.append(("POST", t[0])); return _Resp(200, {"access_token": "tok"})
        def get(self, url, **kw):
            stamps.append(("GET", t[0]))
            if len(stamps) == 4:
                return _Resp(429, {}, headers={"Retry-After": "3"})
            return _Resp(200, {"items": [], "next": None})

    bucket = TokenBucket(6, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    a = SpotifyAdapter(_pcfg(tmp_path), "source", session=S(), cred_path=_cred(tmp_path), bucket=bucket, sleep=lambda s: t.__setitem__(0, t[0] + s))
    for _ in range(12):
        a._get("/me/top/tracks"); t[0] += 2.0
    times = [s for _, s in stamps]
    for s in times:
        assert sum(1 for x in times if s - 60 < x <= s) <= 6
    assert bucket.per_min == 3 and a.request_count == len(stamps)
```
(`_Resp`, `_pcfg`, `_cred` are the helpers already in the ported test file; give `_Resp` a `headers` dict.)

- [ ] **Step 3: Run the tests**

Run: `.venv/bin/pytest tests/test_spotify.py -v` → PASS.

- [ ] **Step 4: Commit**

```bash
git add src/tinkertune/providers/spotify.py tests/test_spotify.py
git commit -m "feat(providers): Spotify adapter port with the configurable rate ceiling and 429 halving

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 14: Mixxx adapter over the `mixxxlib` executable

**Files:**
- Create: `src/tinkertune/providers/mixxx.py`, `tests/bin/mixxxlib`, `tests/fixtures/mixxxlib/make_fixtures.py`, `tests/fixtures/mixxxlib/{info,crate-list,crate-show-1,track-list}.json`
- Test: `tests/test_mixxx.py`

**Interfaces:**
- Produces: `MixxxAdapter(provider, role, run=subprocess.run)`, `create(provider, role)`. Declares roles `{library}`, nouns `{crate, playlist, library}`, signals `{artist_affinity}`, `writable_membership=False` in this cycle. `WHOLE_LIBRARY = "*"`. mixxxlib exit codes map by name: 3 not_found → `ProviderError("mixxxlib not_found: …")`, 5 mixxx_running → `ProviderError("close Mixxx and retry (mixxxlib exit 5: mixxx_running)")`, 6 schema_unsupported, 7 database, every other non-zero → `ProviderError("mixxxlib exit N: …")`. `playlist` reads raise `ProviderError("mixxxlib has no playlist commands yet")` (the follow-on in the mixxxlib spec).
- Consumes: the mixxxlib JSON envelope and shapes from the *mixxxlib Design Spec* §5 and §8: `{"ok": true, "command": "...", "data": …, "warnings": [{"code", "message"}], "mutation"?}`; errors on stderr as `{"ok": false, "error": {"code", "exit_code", "message", "details"}}`; `crate list` data `[{id, name, parent_id, locked, show, autodj_source, track_count}]`; `crate show CRATE --id --tracks` data `{crate, tracks: [track]}`; `track list` data `[track]`; track shape `{id, location: {path, filename, directory, filesize, fs_deleted}, metadata: {artist, title, album, album_artist, year, bpm, key: {id, text}, …}, audio: {duration, filetype, …}, bookkeeping: {datetime_added, …}}`; `info` data includes `schema: {version, ceiling, verdict}`.

- [ ] **Step 1: Build the fixtures from TuneTracker's Mixxx fixture**

`tests/fixtures/mixxxlib/make_fixtures.py` (run once; committed output):
```python
"""Convert TuneTracker's tests/fixtures/mixxx/crate.json (16 canonical records) into mixxxlib envelopes,
so the same sixteen songs flow through the Mixxx adapter and line up with the Spotify playlist fixture."""
import json, sys
from pathlib import Path

src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "src/tunetracker/tests/fixtures/mixxx/crate.json"
out = Path(__file__).parent
recs = json.loads(src.read_text())["records"]


def track(r):
    p = r["local_path"]
    return {"id": int(r["provider_item_id"]),
            "location": {"id": int(r["provider_item_id"]), "path": p, "filename": p.rsplit("/", 1)[1], "directory": p.rsplit("/", 1)[0],
                         "filesize": 1000000, "fs_deleted": False},
            "metadata": {"artist": r["artists"][0]["name"], "title": r["title"], "album": (r["album"] or {}).get("name"),
                         "album_artist": None, "year": ((r["album"] or {}).get("release_date") or "")[:4] or None, "genre": None,
                         "tracknumber": None, "tracktotal": "//", "composer": None, "grouping": None, "comment": None, "rating": 0,
                         "color": None, "url": None, "bpm_lock": False, "bpm": r["bpm"], "key": {"id": 0, "text": r["key"]} if r["key"] else None},
            "audio": {"duration": r["duration_ms"] / 1000, "bitrate": 1411, "samplerate": 44100, "channels": 2, "filetype": r["filetype"],
                      "replaygain": 0.0, "replaygain_peak": 0.0},
            "bookkeeping": {"datetime_added": r["added_at"].replace("Z", ""), "played": False, "timesplayed": 0, "last_played_at": None,
                            "mixxx_deleted": False, "header_parsed": True, "source_synchronized_ms": 0},
            "analysis": {"beats_version": "BeatGrid-2.0", "beats_sub_version": "", "keys_version": "KeyMap-1.0",
                         "beatgrid": {"version": "BeatGrid-2.0", "decoded": True, "bpm": r["bpm"], "first_beat_frame": 0, "first_beat_seconds": 0.0}}}


tracks = [track(r) for r in recs]
env = lambda cmd, data, warnings=(): {"ok": True, "command": cmd, "data": data, "warnings": list(warnings)}
(out / "info.json").write_text(json.dumps(env("info", {"paths": {"db": "/fake/mixxxdb.sqlite"}, "schema": {"version": 39, "ceiling": 40, "verdict": "supported"},
                                                       "mixxx_running": False, "version": "0.1.0"}), indent=1))
(out / "crate-list.json").write_text(json.dumps(env("crate list", [{"id": 1, "name": "World Bass", "parent_id": None, "locked": False, "show": True,
                                                                     "autodj_source": False, "track_count": len(tracks)},
                                                                    {"id": 2, "name": "Warm Up", "parent_id": None, "locked": False, "show": True,
                                                                     "autodj_source": False, "track_count": 0}]), indent=1))
(out / "crate-show-1.json").write_text(json.dumps(env("crate show", {"crate": {"id": 1, "name": "World Bass", "parent_id": None, "locked": False,
                                                                               "show": True, "autodj_source": False, "track_count": len(tracks)},
                                                                     "tracks": tracks}), indent=1))
extra = dict(tracks[0]); extra = json.loads(json.dumps(extra)); extra["id"] = 9999; extra["location"]["id"] = 9999
extra["metadata"]["title"] = "Only In Library"; extra["metadata"]["artist"] = "Nobody"; extra["location"]["path"] = "/home/it/merzik/master/Nobody/Only In Library.aiff"
(out / "track-list.json").write_text(json.dumps(env("track list", tracks + [extra], warnings=[{"code": "mixxx_running", "message": "Mixxx is running; values may be stale", "details": {}}]), indent=1))
print("wrote", [p.name for p in out.glob("*.json")])
```
Run it: `.venv/bin/python tests/fixtures/mixxxlib/make_fixtures.py`.

`tests/bin/mixxxlib` (executable, `chmod +x`; the shebang is Python because mixxxlib is a Python zipapp and the stub must run where only Python exists):
```python
#!/usr/bin/env python3
"""Stand-in for the mixxxlib executable: replays fixtures by argv, exit codes by env (§14)."""
import json, os, sys

args = [a for a in sys.argv[1:] if a != "--json"]
fake_dir = os.environ["MIXXXLIB_FAKE_DIR"]
log = os.environ.get("MIXXXLIB_FAKE_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps(sys.argv[1:]) + "\n")
forced = os.environ.get("MIXXXLIB_FAKE_EXIT")
if forced:
    code = int(forced)
    names = {3: "not_found", 4: "validation", 5: "mixxx_running", 6: "schema_unsupported", 7: "database"}
    sys.stderr.write(json.dumps({"ok": False, "error": {"code": names.get(code, "internal"), "exit_code": code,
                                                        "message": f"forced {names.get(code, 'internal')}", "details": {}}}))
    sys.exit(code)
key = {("info",): "info.json", ("crate", "list"): "crate-list.json", ("track", "list"): "track-list.json"}
cmd = tuple(args[:2]) if args[:1] != ["info"] else ("info",)
if args[:2] == ["crate", "show"]:
    name = f"crate-show-{args[2]}.json"
else:
    name = key.get(cmd)
path = os.path.join(fake_dir, name or "")
if not name or not os.path.exists(path):
    sys.stderr.write(json.dumps({"ok": False, "error": {"code": "not_found", "exit_code": 3, "message": f"no fixture for {args}", "details": {}}}))
    sys.exit(3)
sys.stdout.write(open(path).read())
```

- [ ] **Step 2: Write the failing tests**

`tests/test_mixxx.py`:
```python
import json
import os
from pathlib import Path
import pytest
from tinkertune.config.records import ProviderConfig
from tinkertune.providers.mixxx import MixxxAdapter, create
from tinkertune.errors import ProviderError, UsageError

ROOT = Path(__file__).resolve().parents[1]
FAKE = ROOT / "tests" / "bin" / "mixxxlib"
FIX = ROOT / "tests" / "fixtures" / "mixxxlib"


def _pcfg(**kw):
    return ProviderConfig(note_id="n", name="mixxx", adapter="mixxx", roles=("library",), nouns=("crate", "playlist", "library"),
                          mixxxlib_path=str(FAKE), **kw)


@pytest.fixture(autouse=True)
def _fake_env(monkeypatch):
    monkeypatch.setenv("MIXXXLIB_FAKE_DIR", str(FIX))
    monkeypatch.delenv("MIXXXLIB_FAKE_EXIT", raising=False)


def test_capabilities_and_role():
    a = create(_pcfg(), "library")
    caps = a.describe()
    assert caps.roles == {"library"} and caps.nouns == {"crate", "playlist", "library"} and caps.signals == {"artist_affinity"}
    assert not caps.writable_membership
    with pytest.raises(UsageError):
        create(_pcfg(), "source")


def test_list_and_describe_crates():
    a = create(_pcfg(), "library")
    cs = a.list_containers("crate")
    assert [(c.container_id, c.name, c.item_count, c.parent_id) for c in cs] == [("1", "World Bass", 16, None), ("2", "Warm Up", 0, None)]
    assert a.describe_container("crate", "1").name == "World Bass"
    assert a.describe_container("library", "*").container_id == "*"


def test_fetch_crate_maps_the_track_shape(tmp_path, monkeypatch):
    log = tmp_path / "log"
    monkeypatch.setenv("MIXXXLIB_FAKE_LOG", str(log))
    a = create(_pcfg(settings_path="/fake/settings"), "library")
    snap = a.fetch_container("crate", "1")
    assert snap.provider == "mixxx" and snap.noun == "crate" and snap.name == "World Bass" and len(snap.records) == 16
    r = snap.records[0].to_dict()
    assert r == {"provider": "mixxx", "provider_item_id": "551", "isrc": None, "title": "Bloom",
                 "artists": [{"name": "ASHEZ", "provider_artist_id": None}],
                 "album": {"name": "Feel", "provider_album_id": None, "release_date": "2025"},
                 "duration_ms": 200000, "added_at": "2026-09-23T12:28:23Z", "position": 1,
                 "local_path": "/home/it/merzik/master/ASHEZ/Bloom.aiff", "filetype": "aiff", "bpm": 140.0, "key": "Am"}
    assert snap.meta["paths_verified"] == 0 and snap.meta["paths_missing"] == 16 and snap.meta["schema"] == {"version": 39, "ceiling": 40, "verdict": "supported"}
    calls = [json.loads(l) for l in log.read_text().splitlines()]
    assert ["--settings-path", "/fake/settings", "info", "--json"] in calls
    assert ["--settings-path", "/fake/settings", "crate", "show", "1", "--id", "--tracks", "--json"] in calls


def test_paths_are_checked_on_disk(tmp_path):
    a = create(_pcfg(), "library")
    real = Path("/home/it/merzik/master/ASHEZ/Bloom.aiff")
    a._exists = lambda p: p == str(real)        # injectable for the test; default is os.path.exists
    snap = a.fetch_container("crate", "1")
    assert snap.meta["paths_verified"] == 1 and snap.meta["paths_missing"] == 15 and str(real) not in snap.meta["missing_paths"]


def test_whole_library_container_and_warning_relay():
    a = create(_pcfg(), "library")
    snap = a.fetch_container("library", "*")
    assert snap.container_id == "*" and snap.name == "Mixxx library" and len(snap.records) == 17
    assert snap.meta["mixxx_running"] is True and "mixxx_running" in [w["code"] for w in snap.meta["warnings"]]


def test_exit_codes_are_relayed(monkeypatch):
    a = create(_pcfg(), "library")
    monkeypatch.setenv("MIXXXLIB_FAKE_EXIT", "5")
    with pytest.raises(ProviderError) as e:
        a.fetch_container("crate", "1")
    assert "close Mixxx and retry" in str(e.value) and "exit 5" in str(e.value)
    monkeypatch.setenv("MIXXXLIB_FAKE_EXIT", "6")
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "schema_unsupported" in str(e.value)


def test_missing_executable_is_a_provider_error():
    a = create(_pcfg(mixxxlib_path="/nonexistent/mixxxlib"), "library")
    with pytest.raises(ProviderError) as e:
        a.list_containers("crate")
    assert "mixxxlib" in str(e.value) and "not found" in str(e.value)


def test_playlists_wait_for_the_follow_on():
    with pytest.raises(ProviderError):
        create(_pcfg(), "library").list_containers("playlist")


def test_fetch_signals_is_empty():
    assert create(_pcfg(), "library").fetch_signals() == {}
```

- [ ] **Step 3: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_mixxx.py -v` → FAIL with `ModuleNotFoundError`.

- [ ] **Step 4: Implement `providers/mixxx.py`**

```python
"""Mixxx adapter, library role, over the mixxxlib executable (§7.3). Never opens mixxxdb.sqlite."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable

from tinkertune.config.records import ProviderConfig
from tinkertune.errors import ProviderError
from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot

WHOLE_LIBRARY = "*"
WHOLE_LIBRARY_NAME = "Mixxx library"
EXIT_NAMES = {1: "internal", 2: "usage", 3: "not_found", 4: "validation", 5: "mixxx_running", 6: "schema_unsupported",
              7: "database", 8: "confirmation_required", 9: "tag_error", 10: "unhealthy"}
CAPS = AdapterCapabilities(roles=frozenset({"library"}), nouns=frozenset({"crate", "playlist", "library"}),
                           signals=frozenset({"artist_affinity"}), writable_membership=False)


def _iso_z(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class MixxxAdapter(Adapter):
    def __init__(self, provider: ProviderConfig, role: str, run: Callable[..., Any] = subprocess.run):
        super().__init__(provider, role)
        self._run = run
        self._exists = os.path.exists
        self._info: dict | None = None

    def describe(self) -> AdapterCapabilities:
        return CAPS

    # ── subprocess ──
    def _call(self, *cmd: str) -> dict[str, Any]:
        argv = [self.provider.mixxxlib_path]
        if self.provider.settings_path:
            argv += ["--settings-path", self.provider.settings_path]
        argv += [*cmd, "--json"]
        self.request_count += 1
        try:
            p = self._run(argv, capture_output=True, text=True, check=False)
        except FileNotFoundError as exc:
            raise ProviderError(f"mixxxlib executable not found at {self.provider.mixxxlib_path!r} (set mixxxlibPath on the provider note)") from exc
        if p.returncode != 0:
            name = EXIT_NAMES.get(p.returncode, "unknown")
            try:
                err = json.loads(p.stderr or "{}").get("error") or {}
                message = err.get("message") or p.stderr.strip()
            except ValueError:
                message = p.stderr.strip()
            if p.returncode == 5:
                raise ProviderError(f"close Mixxx and retry (mixxxlib exit 5: mixxx_running: {message})")
            raise ProviderError(f"mixxxlib exit {p.returncode}: {name}: {message}")
        try:
            env = json.loads(p.stdout)
        except ValueError as exc:
            raise ProviderError(f"mixxxlib printed no JSON envelope for {' '.join(cmd)}: {p.stdout[:200]!r}") from exc
        if not env.get("ok"):
            raise ProviderError(f"mixxxlib reported failure for {' '.join(cmd)}: {env}")
        return env

    def _info_meta(self) -> dict[str, Any]:
        if self._info is None:
            self._info = self._call("info")
        data = self._info.get("data") or {}
        return {"schema": data.get("schema"), "mixxxlib_version": data.get("version"),
                "schema_unverified": any(w.get("code") == "schema_unverified" for w in self._info.get("warnings") or [])}

    # ── containers ──
    def _list_containers(self, noun: str) -> list[ContainerInfo]:
        if noun == "library":
            return [ContainerInfo(WHOLE_LIBRARY, WHOLE_LIBRARY_NAME, None)]
        if noun == "playlist":
            raise ProviderError("mixxxlib has no playlist commands yet (its follow-on after nested crates); use a crate or the whole library")
        env = self._call("crate", "list")
        return [ContainerInfo(str(c["id"]), c["name"], c.get("track_count"), str(c["parent_id"]) if c.get("parent_id") is not None else None)
                for c in env["data"]]

    def _fetch_container(self, noun: str, container_id: str) -> Snapshot:
        meta: dict[str, Any] = dict(self._info_meta())
        if noun == "library":
            env = self._call("track", "list")
            name, tracks = WHOLE_LIBRARY_NAME, env["data"]
        elif noun == "crate":
            env = self._call("crate", "show", container_id, "--id", "--tracks")
            name, tracks = env["data"]["crate"]["name"], env["data"]["tracks"]
        else:
            raise ProviderError("mixxxlib has no playlist commands yet")
        warnings = env.get("warnings") or []
        meta["warnings"] = warnings
        meta["mixxx_running"] = any(w.get("code") == "mixxx_running" for w in warnings)
        records: list[CanonicalRecord] = []
        missing: list[str] = []
        for i, t in enumerate(sorted(tracks, key=lambda t: t["id"]), start=1):
            path = t["location"]["path"]
            if not self._exists(path):
                missing.append(path)
            md, audio, book = t.get("metadata") or {}, t.get("audio") or {}, t.get("bookkeeping") or {}
            key = md.get("key") or {}
            records.append(CanonicalRecord(
                provider=self.provider.name, provider_item_id=str(t["id"]), isrc=None, title=md.get("title") or "",
                artists=[{"name": md.get("artist") or "", "provider_artist_id": None}],
                album={"name": md["album"], "provider_album_id": None, "release_date": md.get("year")} if md.get("album") else None,
                duration_ms=int(round((audio.get("duration") or 0) * 1000)) or None, added_at=_iso_z(book.get("datetime_added")),
                position=i, local_path=path, filetype=audio.get("filetype"), bpm=md.get("bpm"), key=key.get("text") if isinstance(key, dict) else key,
            ))
        meta.update({"row_count": len(tracks), "paths_verified": len(tracks) - len(missing), "paths_missing": len(missing),
                     "missing_paths": missing, "fs_deleted_trusted": False, "requests": self.request_count})
        return Snapshot(self.provider.name, noun, container_id, name, records, meta)

    def fetch_signals(self, skip: frozenset[str] = frozenset()) -> dict[str, list[CanonicalRecord]]:
        return {}


def create(provider: ProviderConfig, role: str) -> MixxxAdapter:
    return MixxxAdapter(provider, role)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `chmod +x tests/bin/mixxxlib && .venv/bin/pytest tests/test_mixxx.py -v` → PASS.

- [ ] **Step 6: Commit**

```bash
git add src/tinkertune/providers/mixxx.py tests/bin/mixxxlib tests/fixtures/mixxxlib tests/test_mixxx.py
git commit -m "feat(providers): Mixxx adapter over the mixxxlib executable with fixture replay

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 15: `tinkertune fetch`

**Files:**
- Create: `src/tinkertune/cli/fetch.py`, `src/tinkertune/providers/fetch.py`
- Modify: `src/tinkertune/cli/__init__.py`
- Test: `tests/test_cli_fetch.py`

**Interfaces:**
- Produces: `providers/fetch.py`: `fetch_container(paths, adapter, ref, role, out) -> meta`, `fetch_signals(paths, adapter, force, out) -> dict`, `SAVED_CACHE_DAYS = 7`, `CACHED_SIGNALS = ("saved",)`; snapshot `_meta` carries `container_name`, `container_noun`, `role`, `provider`, and the adapter's meta. `tinkertune fetch [--role source|library] [--signals] [--all] [--force-signals] [--pair ID]`.
- Writing command: takes both locks; needs a marker (§3).

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_fetch.py` (adapters stubbed by monkeypatching `providers.interface.load_adapter` with a fixture-replaying adapter; the real Spotify adapter is never hit):
```python
import json
from pathlib import Path
import pytest
from tinkertune.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot
from tinkertune.providers.snapshot import read_snapshot
from tests.helpers import fake_project, run

FIX = Path(__file__).resolve().parent / "fixtures"


class FakeSource(Adapter):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset({"top_tracks", "saved", "recently_played", "container_recency"}), False)
    def describe(self): return self.CAPS
    def _list_containers(self, noun): return [ContainerInfo("3QxQjPKOLDbjtJRUEe7VLi", "World Bass Extended", 18), ContainerInfo("white", "White", 2)]
    def _fetch_container(self, noun, cid):
        _, recs = read_snapshot(FIX / "spotify" / "playlist.json")
        recs = [CanonicalRecord.from_dict(r) for r in recs]
        if cid == "white":
            recs = recs[:2]
        self.request_count += 1
        return Snapshot("spotify", noun, cid, self.describe_container(noun, cid).name, recs, {"episodes_skipped": 0})
    def fetch_signals(self, skip=frozenset()):
        out = {}
        for name in ("top-long", "top-medium", "top-short", "saved", "recent"):
            if name in skip: continue
            _, recs = read_snapshot(FIX / "spotify" / "signals" / f"{name}.json")
            out[name] = [CanonicalRecord.from_dict(r) for r in recs]
        return out


class FakeLibrary(Adapter):
    CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"crate", "library"}), frozenset({"artist_affinity"}), False)
    def describe(self): return self.CAPS
    def _list_containers(self, noun): return [ContainerInfo("1", "World Bass", 16)] if noun == "crate" else [ContainerInfo("*", "Mixxx library")]
    def _fetch_container(self, noun, cid):
        from tinkertune.providers.mixxx import MixxxAdapter
        import os
        a = MixxxAdapter.__new__(MixxxAdapter); a.provider, a.role, a.request_count, a._exists, a._info = self.provider, "library", 0, (lambda p: False), {"data": {}}
        a._run = lambda argv, **kw: __import__("subprocess").run([str(FIX.parent / "bin" / "mixxxlib"), *argv[1:]], capture_output=True, text=True,
                                                                  env={**os.environ, "MIXXXLIB_FAKE_DIR": str(FIX / "mixxxlib")})
        return a._fetch_container(noun, cid)
    def fetch_signals(self, skip=frozenset()): return {}


@pytest.fixture(autouse=True)
def _stub_adapters(monkeypatch):
    import tinkertune.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeSource(p, role) if p.adapter == "spotify" else FakeLibrary(p, role))


def test_fetch_writes_both_snapshots_and_reports_hashes(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch"], root)
    assert code == 0, err
    assert "spotify:playlist 'World Bass Extended' → 18 records, new" in out and "mixxx:crate 'World Bass' → 16 records, new" in out
    assert "requests: spotify 1" in out
    meta, recs = read_snapshot(root / "state/providers/spotify/snapshots/playlist-3QxQjPKOLDbjtJRUEe7VLi.json")
    assert meta["role"] == "source" and meta["container_name"] == "World Bass Extended" and meta["container_noun"] == "playlist"
    code, out, _ = run(["fetch"], root)
    assert "unchanged" in out


def test_fetch_includes_tag_mapping_containers(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships, Ref
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    white = Ref("source_container", "spotify:white")
    b.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source", "containerNoun": "playlist",
                                             "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    b.create_config("tag_mapping", "white", {"tagValue": "color/white", "enabled": True}, {"container": b.find("source_container", white.identity).note_id})
    code, out, err = run(["fetch", "--role", "source"], root)
    assert code == 0 and "spotify:playlist 'White' → 2 records, new" in out
    assert not (root / "state/providers/mixxx").exists()


def test_signals_and_cache(tmp_path):
    root = fake_project(tmp_path)
    code, out, _ = run(["fetch", "--signals"], root)
    assert code == 0 and "spotify:signal saved" in out and (root / "state/providers/spotify/signals/saved.json").exists()
    code, out, _ = run(["fetch", "--signals"], root)
    assert "signal 'saved' is fresher than 7 days; kept" in out
    code, out, _ = run(["fetch", "--signals", "--force-signals"], root)
    assert "spotify:signal saved" in out


def test_signals_refused_for_a_signal_less_adapter(tmp_path, monkeypatch):
    root = fake_project(tmp_path)
    import tinkertune.providers.fetch as f
    monkeypatch.setattr(f, "load_adapter", lambda p, role: FakeLibrary(p, role) if p.adapter == "mixxx" else _NoSignals(p, role))
    code, out, err = run(["fetch", "--signals"], root)
    assert code == 2 and "declares no signals" in err


class _NoSignals(FakeSource):
    CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset(), False)


def test_container_name_mismatch_aborts(tmp_path):
    root = fake_project(tmp_path)
    from tinkertune.backends.fake import FakeBackend
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    for p in b.list("pair"):
        b.notes[p.note_id].labels = [l for l in b.notes[p.note_id].labels if l[0] != "sourceContainerId"] + [("sourceContainerId", "nope", False)]
    b._save()
    code, out, err = run(["fetch"], root)
    assert code == 9 and "no playlist with id 'nope'" in err


def test_fetch_needs_a_marker(tmp_path, monkeypatch):
    import tinkertune.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [("lib9", "L")])
    code, out, err = run(["fetch"], tmp_path, env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 3 and "no TINKERTUNE.md here; run `tinkertune setup --write-marker <noteId>`" in err
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_fetch.py -v` → FAIL (no `fetch` command).

- [ ] **Step 3: Implement**

`src/tinkertune/providers/fetch.py` (port of TuneTracker's `bin/fetch.py` driver, now over `WantedContainer`s):
```python
"""Generic fetch driver (§9.1): resolves adapters, verifies container ids against names, writes snapshots."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from tinkertune.config.records import ContainerRef, LibraryConfig
from tinkertune.errors import ProviderError
from tinkertune.providers.interface import Adapter, load_adapter
from tinkertune.providers.snapshot import read_snapshot, write_snapshot
from tinkertune.state.paths import StatePaths

SAVED_CACHE_DAYS = 7
CACHED_SIGNALS = ("saved",)


class AdapterPool:
    def __init__(self, config: LibraryConfig):
        self.config, self._pool = config, {}

    def get(self, ref: ContainerRef, role: str) -> Adapter:
        key = (ref.provider.name, role)
        if key not in self._pool:
            self._pool[key] = load_adapter(ref.provider, role)
        return self._pool[key]

    def request_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for (name, _), a in self._pool.items():
            out[name] = out.get(name, 0) + a.request_count
        return out


def _previous_hash(path: Path) -> str | None:
    if not path.exists():
        return None
    try:
        return read_snapshot(path)[0].get("content_hash")
    except Exception:  # noqa: BLE001
        return None


def fetch_container(paths: StatePaths, adapter: Adapter, ref: ContainerRef, role: str, out: Callable[[str], None]) -> dict:
    desc = adapter.describe_container(ref.noun, ref.container_id)
    if desc is None:
        raise ProviderError(f"{ref.provider.name}: no {ref.noun} with id {ref.container_id!r}")
    snap = adapter.fetch_container(ref.noun, ref.container_id)
    path = paths.snapshot_path(ref.provider.name, ref.noun, ref.container_id)
    before = _previous_hash(path)
    extra = {"provider": ref.provider.name, "container_name": snap.name, "container_noun": ref.noun, "container_id": ref.container_id, "role": role}
    extra.update(snap.meta)
    meta = write_snapshot(path, f"{ref.provider.name}:{ref.noun}:{ref.container_id}", [r.to_dict() for r in snap.records], extra_meta=extra)
    status = "unchanged" if before == meta["content_hash"] else ("new" if before is None else "CHANGED")
    out(f"{ref.provider.name}:{ref.noun} {snap.name!r} → {len(snap.records)} records, {status} ({path.relative_to(paths.root)})")
    for k in ("paths_verified", "paths_missing", "episodes_skipped", "local_files_skipped", "mixxx_running"):
        if k in snap.meta:
            out(f"    {k}: {snap.meta[k]}")
    return meta


def _fresh(path: Path, days: int) -> bool:
    if not path.exists():
        return False
    try:
        ts = datetime.strptime(read_snapshot(path)[0]["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return False
    return datetime.now(timezone.utc) - ts < timedelta(days=days)


def fetch_signals(paths: StatePaths, adapter: Adapter, force: bool, out: Callable[[str], None]) -> dict[str, dict]:
    name = adapter.provider.name
    skip = frozenset(s for s in CACHED_SIGNALS if not force and _fresh(paths.signal_path(name, s), SAVED_CACHE_DAYS))
    for s in sorted(skip):
        out(f"{name}: signal {s!r} is fresher than {SAVED_CACHE_DAYS} days; kept (use --force-signals)")
    result = {}
    for sig, records in adapter.fetch_signals(skip=skip).items():
        path = paths.signal_path(name, sig)
        before = _previous_hash(path)
        meta = write_snapshot(path, f"{name}:signal:{sig}", [r.to_dict() for r in records])
        status = "unchanged" if before == meta["content_hash"] else ("new" if before is None else "CHANGED")
        out(f"{name}:signal {sig} → {len(records)} records, {status}")
        result[sig] = meta
    return result
```

`src/tinkertune/cli/fetch.py`:
```python
from __future__ import annotations

import typer

from tinkertune.cli._context import open_session
from tinkertune.config.records import resolve_pair, wanted_containers
from tinkertune.errors import UsageError
from tinkertune.providers.fetch import AdapterPool, fetch_container, fetch_signals


def fetch(ctx: typer.Context,
          role: str | None = typer.Option(None, "--role", help="source|library: one side only"),
          signals: bool = typer.Option(False, "--signals", help="also refresh the source provider's listening signals"),
          all_: bool = typer.Option(False, "--all", help="both sides plus signals"),
          force_signals: bool = typer.Option(False, "--force-signals", help="refetch the weekly-cached signals now")) -> None:
    """Pull snapshots from the providers: every wanted container (pair sources and tag-mapping containers) and the pair's library container."""
    if role not in (None, "source", "library"):
        raise UsageError("--role must be source or library")
    s = open_session(ctx, writing=True)
    pair = resolve_pair(s.config, ctx.obj.pair)
    pool = AdapterPool(s.config)
    with s.locked():
        roles = [role] if role else ["source", "library"]
        only_signals = signals and not all_ and not role
        if not only_signals:
            if "source" in roles:
                for w in wanted_containers(s.config, pair, s.backend.list("source_container")):
                    fetch_container(s.paths, pool.get(w.ref, "source"), w.ref, "source", typer.echo)
            if "library" in roles:
                fetch_container(s.paths, pool.get(pair.library, "library"), pair.library, "library", typer.echo)
        if signals or all_:
            adapter = pool.get(pair.source, "source")
            if not adapter.describe().signals:
                raise UsageError(f"adapter {pair.source.provider.adapter!r} declares no signals; nothing to fetch with --signals")
            fetch_signals(s.paths, adapter, force_signals, typer.echo)
        counts = pool.request_counts()
        rates = {p.name: p.rate_limit_per_minute for p in s.config.providers.values()}
        typer.echo("requests: " + "  ".join(f"{n} {c}" + (f" (rate {rates[n]}/min)" if rates.get(n) else "") for n, c in sorted(counts.items())))
```

Register: `from tinkertune.cli.fetch import fetch as _fetch_cmd; app.command("fetch")(_fetch_cmd)`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cli_fetch.py -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/providers/fetch.py src/tinkertune/cli tests/test_cli_fetch.py
git commit -m "feat(cli): fetch command over every wanted container with signal caching and request counts

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

# Phase C — The gap pipeline

### Task 16: Port `match` and `state_machine`

**Files:**
- Create: `src/tinkertune/core/match.py`, `src/tinkertune/core/state_machine.py`
- Test: `tests/test_match.py`, `tests/test_state_machine.py`

**Interfaces:**
- Produces: `match.py` unchanged API from TuneTracker (`artist_set`, `record_norm`, `identity_of`, `LogicalTrack`, `collapse_source`, `LibraryGroup`, `group_library`, `Matched`, `DiffResult`, `compute_diff`, `fresh_matches`, `find_near_misses`) except that `compute_diff` takes a `BindingSet` (Task 18) with `override_for(isrc, provider_item_ids) -> tuple[str, ...]` and `rejected_ids_for(isrc, provider_item_ids) -> set[str]`, and the precedence ladder is **binding → ISRC → fresh** (§9.2): `via ∈ {"binding", "isrc", "fresh"}`, no auto-binding persistence; `state_machine.py`: `STATES`, `ACTORS`, `IllegalTransition`, `TRANSITIONS`, `transition(state: dict, to, actor, **guards) -> dict`, `sync_advance_to_playable(state) -> dict | None`, `is_owner_edge(frm, to) -> bool`. `state` is a dict with camelCase keys `status`, `statusNote`, `recheckAfter`, `links` (a list of link dicts).

- [ ] **Step 1: Port `match.py`**

Copy `~/src/tunetracker/bin/lib/match.py` to `src/tinkertune/core/match.py` and apply:
1. `from lib.normalize import …` → `from tinkertune.core.normalize import …`; drop `from lib.bindings import Bindings` and type the parameter as `"BindingSet"` under `TYPE_CHECKING` from `tinkertune.core.bindings`.
2. Replace the body of the per-track loop in `compute_diff` with the three-rung ladder:
```python
    by_isrc: dict[str, list[LibraryGroup]] = {}
    for g in library_groups.values():
        for r in g.records:
            if r.get("isrc"):
                by_isrc.setdefault(r["isrc"], []).append(g)
    for t in source_tracks:
        if t.identity in excluded or t.norm_key in excluded:
            excluded_source.append(t)
            claimed_keys.add(t.norm_key)
            continue
        rejected = bindings.rejected_ids_for(t.isrc, t.provider_item_ids)
        ids = [i for i in bindings.override_for(t.isrc, t.provider_item_ids) if i in all_library_ids and i not in rejected]   # 1 binding notes
        via = "binding" if ids else ""
        if not ids and t.isrc:                                                                                              # 2 ISRC
            ids = [i for g in by_isrc.get(t.isrc, []) for i in g.item_ids if i not in rejected]
            via = "isrc" if ids else ""
        if not ids:                                                                                                         # 3 normalised match
            ids = [i for g in fresh_matches(t, by_title) for i in g.item_ids if i not in rejected]
            via = "fresh" if ids else ""
        if ids:
            both.append(Matched(track=t, library_item_ids=ids, via=via))
            claimed_keys.update(id_to_key[i] for i in ids)
        else:
            source_only.append(t)
```
3. Remove `new_bindings` from `DiffResult` and the `bindings` field; keep everything else verbatim (the four traps live in `normalize`/`match`).

Port `~/src/tunetracker/tests/test_match.py` → `tests/test_match.py`: imports rewritten; wherever a test built a `Bindings()` object, build `BindingSet([])`; where it added an override, use `BindingSet([BindingRule("match", "<source id or isrc:X>", ("<lib id>",))])`; rejection → `BindingRule("notMatch", …)`. Replace assertions on `via == "manual"` with `"binding"` and on `via == "binding"` (TuneTracker's remembered auto-binding) with `"fresh"` — remembered auto bindings no longer exist. Add one test:
```python
def test_isrc_rung_wins_over_title_match():
    src = collapse_source([_rec("spotify", "1", "CA123", "Koto", ["CloZee"])])
    lib = group_library([_rec("mixxx", "9", "CA123", "Something Else", ["Other"], path="/x.aiff"), _rec("mixxx", "10", None, "Koto", ["CloZee"], path="/y.aiff")])
    r = compute_diff(src, lib, BindingSet([]))
    assert r.both[0].library_item_ids == ["9"] and r.both[0].via == "isrc"
```
(`_rec` is the record factory the ported test file already has; give it an `isrc` positional.)

- [ ] **Step 2: Port `state_machine.py`**

Copy `~/src/tunetracker/bin/lib/state_machine.py` to `src/tinkertune/core/state_machine.py` and apply:
1. Rename keys read from the state dict: `status_note` → `statusNote`, `recheck_after` → `recheckAfter`. `links` stays.
2. Add the §9.4 owner edge: `("missing", "acquired"): Edge("owner", None, "owner bought it without research")`.
3. Add:
```python
def is_owner_edge(frm: str, to: str) -> bool:
    e = TRANSITIONS.get((frm, to))
    return e is not None and e.actor in ("owner", "either")
```
4. Rename the function parameter `fm` to `state` throughout (cosmetic; the dict is no longer frontmatter).

Port `tests/test_state_machine.py` with the key renames and add:
```python
def test_missing_to_acquired_is_the_owners():
    assert transition({"status": "missing", "links": []}, "acquired", "owner")["status"] == "acquired"
    with pytest.raises(IllegalTransition):
        transition({"status": "missing", "links": []}, "acquired", "agent")


def test_owner_edges():
    assert is_owner_edge("sourced", "acquired") and is_owner_edge("missing", "acquired") and is_owner_edge("sourced", "missing")
    assert not is_owner_edge("missing", "sourced") and not is_owner_edge("playable", "missing")
```

- [ ] **Step 3: Run the tests**

Run: `.venv/bin/pytest tests/test_match.py tests/test_state_machine.py tests/test_normalize.py -v` → PASS (Task 18 supplies `core/bindings.py`; until then create it with just `BindingRule` and `BindingSet` as specified in Task 18 Step 3 — do that now, the tests here need it).

- [ ] **Step 4: Commit**

```bash
git add src/tinkertune/core tests/test_match.py tests/test_state_machine.py
git commit -m "feat(core): port matching with the binding/ISRC/fresh ladder and the state machine with the owner edges

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 17: Port `score` and write `docs/SCORING.md`

**Files:**
- Create: `src/tinkertune/core/score.py`, `docs/SCORING.md`
- Test: `tests/test_score.py`

**Interfaces:**
- Produces: TuneTracker's API with one change: `available_signals(source: AdapterCapabilities, library: AdapterCapabilities) -> list[Signal]` — a signal is available when the source adapter declares it, except `artist_affinity`, which is available when the library adapter declares it. `score_track(track, index, affinity, max_affinity, recency_pct, available, provider, affinity_names=None) -> ScoreResult`, `ScoreResult.to_dict()` → `{"score", "tier", "signals", "score_basis"}` (keys renamed from `priority_score`/`priority_tier`), `order_key(points, tier, isrc, identity)`, `TIERS`, `SIGNALS`, `SignalIndex`, `artist_affinity_table`, `artist_display_names`, `affinity_points`, `recency_percentiles`.

- [ ] **Step 1: Port**

Copy `~/src/tunetracker/bin/lib/score.py` to `src/tinkertune/core/score.py`:
1. Imports: `from tinkertune.core.match import LogicalTrack, artist_set`, `from tinkertune.core.normalize import normalize_artists`; drop `ProviderConfig`; add `from tinkertune.providers.interface import AdapterCapabilities` **only under `TYPE_CHECKING`** (core must not import providers at runtime; the independence test greps for `tinkertune.providers` outside a `TYPE_CHECKING` block).
2. `Signal.capability` becomes the capability name itself (`"top_tracks"`, `"artist_affinity"`, `"saved"`, `"recently_played"`, `"container_recency"`).
3. Replace `available_signals`:
```python
def available_signals(source: "AdapterCapabilities", library: "AdapterCapabilities | None") -> list[Signal]:
    """§7.2: weights renormalise over the signals the adapters declare. artist_affinity is the library side's."""
    out = []
    for s in SIGNALS:
        if s.name == "artist_affinity":
            if library is not None and "artist_affinity" in library.signals:
                out.append(s)
        elif s.name in source.signals:
            out.append(s)
    return out
```
4. `ScoreResult.to_dict()` returns `{"score": self.points, "tier": self.tier, "signals": self.signals, "score_basis": self.score_basis}`.

Port `tests/test_score.py` with the renames; where it built a `ProviderConfig` to call `available_signals`, build `AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset({...}), False)` and a library caps with `{"artist_affinity"}`. Add:
```python
def test_renormalisation_example_from_scoring_md():
    src = AdapterCapabilities(frozenset({"source"}), frozenset({"x"}), frozenset({"container_recency"}), False)
    lib = AdapterCapabilities(frozenset({"library"}), frozenset({"y"}), frozenset({"artist_affinity"}), False)
    av = available_signals(src, lib)
    assert [s.name for s in av] == ["artist_affinity", "container_recency"] and round(weight_scale(av), 4) == round(100 / 30, 4)
```

- [ ] **Step 2: Write `docs/SCORING.md`** (the numbers, out of the spec's prose; §9.3)

```markdown
# Scoring — the ranking numbers

Lives in `src/tinkertune/core/score.py`; tested by `tests/test_score.py`. Every score is a proxy for a play count the
providers never expose. A score is a pure function of the signal snapshots: same inputs, same score.

## Signals and weights (100 points)

| Signal | Weight | Fires when | Capability (declared by) |
|---|---|---|---|
| top tracks | 40 | the track is in the source's top 50 for any range; `40 × (1 − 0.6 × (rank − 1) / 49) × range weight`, max over ranges (long 1.0, medium 0.8, short 0.6) | `top_tracks` (source) |
| artist affinity | 25 | `25 × log1p(library count of the track's best artist) / log1p(max library count)`; max over the track's artists | `artist_affinity` (library) |
| saved | 20 | the track is in the owner's saved tracks | `saved` (source) |
| recently played | 10 | the track is in the 50 most recently played | `recently_played` (source) |
| container recency | 5 | `5 × percentile rank of the song's earliest addedAt across its wanted containers` | `container_recency` (source) |

`score = round(sum)`; `tier`: A ≥ 70, B ≥ 50, C ≥ 30, else D. Queue order: tier, score descending, ISRC ascending.

## Renormalisation and `scoreBasis`

Weights renormalise over the signals the adapters declare: `scale = 100 / sum(weights of available signals)`. A source with only
`container_recency` against a library with `artist_affinity` scores affinity 83.3 and recency 16.7. Every song records
`scoreBasis` = `{provider, signals_available, weight_scale}`; scores with different bases are never compared, by the tool or by the owner.

## Stability

Signals refresh only on `fetch --signals` (saved tracks are cached seven days); `sync --freeze-scores` reuses the previous
diff's scores; the report lists every score delta.
```

- [ ] **Step 3: Run the tests**

Run: `.venv/bin/pytest tests/test_score.py -v` → PASS.

- [ ] **Step 4: Commit**

```bash
git add src/tinkertune/core/score.py docs/SCORING.md tests/test_score.py
git commit -m "feat(core): port scoring with adapter-declared signals and write docs/SCORING.md

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 18: Bindings from notes and the per-pair diff

**Files:**
- Create: `src/tinkertune/core/bindings.py`, `src/tinkertune/core/diff.py`, `tests/fixtures/providers.py` (the stub adapters from Task 15's test, moved here for reuse), `tests/fixtures/spotify/white.json`
- Test: `tests/test_bindings.py`, `tests/test_diff.py`

**Interfaces:**
- Produces: `bindings.BindingRule(kind, source_item_id, library_item_ids)`, `bindings.BindingSet(rules)` with `override_for`, `rejected_ids_for`, `BindingSet.from_config(bindings: list[BindingConfig])`; `diff.ContainerSnap`, `diff.load_container(paths, ref) -> ContainerSnap` (raises `UsageError("no snapshot for … ; run `tinkertune fetch` first")`), `diff.load_signals(paths, provider) -> (signals, hashes)`, `diff.compute_pair_diff(...) -> dict` (the `diff.json` document, schema 2), `diff.write_diff(paths, pair_id, doc)`, `diff.read_diff(paths, pair_id)`.

**The `diff.json` document (schema 2):**
```jsonc
{"_meta": {"schema": 2, "pair": "world-bass", "computed_at": "…Z",
           "containers": {"spotify:3QxQ…": {"role": "source", "provider": "spotify", "noun": "playlist", "container_id": "…", "name": "…",
                                             "snapshot_hash": "sha256:…", "fetched_at": "…", "is_pair_source": true, "tag_values": [],
                                             "record_count": 18, "meta": {…adapter meta…}},
                          "mixxx:1": {"role": "library", …}},
           "library": "mixxx:1", "signal_hashes": {…}, "signals_loaded": [...], "score_basis": {…}, "frozen_scores": false},
 "summary": {"source_records", "source_tracks", "library_rows", "library_tracks", "source_only", "both", "library_only", "excluded", "near_misses", "no_isrc",
             "per_container": {"spotify:3QxQ…": {"wanted": 18, "playable": 12, "gap": 6}}},
 "songs": [ {"identity": "isrc:…", "isrc": "…", "norm_key": "…", "title": "…", "artists": [{"name", "provider_artist_id"}], "album": {…} | null,
             "duration_ms": 1, "added_at": "…Z" | null, "position": 1 | null, "provider": "spotify",
             "provider_item_ids": ["…"], "library_item_ids": ["…"], "library_records": [{"provider_item_id", "local_path", "filetype", "bpm", "key", "added_at", "title"}],
             "wanted_in": ["spotify:3QxQ…", "spotify:white"], "playable_in": ["mixxx:1"] | [], "direction": "source_only|both|library_only",
             "via": "binding|isrc|fresh|", "tags": ["color/white"], "score": {"score", "tier", "signals", "score_basis"} | null, "excluded": false} ],
 "near_misses": [...], "artists": {"<norm>": {"name", "library_count", "affinity_points"}}, "log": ["…"]}
```
Library-only songs are in `songs` too (direction `library_only`, identity `<provider>:<lowest item id>`, no score). A song's `added_at` is the earliest across its wanted containers; `position` is its position in the pair's source container, else `null`.

- [ ] **Step 1: Write the failing tests**

`tests/test_bindings.py`:
```python
from tinkertune.config.records import BindingConfig
from tinkertune.core.bindings import BindingRule, BindingSet


def test_match_and_not_match_rules():
    bs = BindingSet([BindingRule("match", "5smz", ("700",)), BindingRule("match", "isrc:CA1", ("701", "702")), BindingRule("notMatch", "9abc", ("880",))])
    assert bs.override_for(None, ["5smz"]) == ("700",)
    assert bs.override_for("CA1", ["zzz"]) == ("701", "702")
    assert bs.override_for("XX", ["other"]) == ()
    assert bs.rejected_ids_for(None, ["9abc"]) == {"880"} and bs.rejected_ids_for(None, ["5smz"]) == set()


def test_from_config():
    bs = BindingSet.from_config([BindingConfig("n", "match", "5smz", ("700",)), BindingConfig("n2", "notMatch", "isrc:X", ("1",))])
    assert bs.override_for(None, ["5smz"]) == ("700",) and bs.rejected_ids_for("X", []) == {"1"}
```

`tests/fixtures/spotify/white.json`: a snapshot with three records — copy the first two records of `playlist.json` and add a third record that is in no other container:
```json
{"added_at": "2026-09-30T10:00:00Z", "album": {"name": "Only White", "provider_album_id": "albwhite", "release_date": "2026-01-01", "album_type": "single", "total_tracks": 1, "artists": [{"name": "Nobody Else", "provider_artist_id": "artnobody"}], "cover_url": null},
 "artists": [{"name": "Nobody Else", "provider_artist_id": "artnobody"}], "duration_ms": 180000, "isrc": "ZZWHITE00001", "position": 3,
 "provider": "spotify", "provider_item_id": "whiteonly1", "title": "Only In White", "local_path": null, "filetype": null, "bpm": null, "key": null}
```
Wrap it in the snapshot shape (`_meta` with `content_hash` computed by `write_snapshot`; easiest: write a tiny script that loads `playlist.json`, builds the three records and calls `write_snapshot(..., fetched_at="2026-10-01T00:00:00Z", extra_meta={"container_name": "White", "container_noun": "playlist", "role": "source", "provider": "spotify", "container_id": "white"})`).

`tests/fixtures/providers.py`: move `FakeSource`, `FakeLibrary`, `_NoSignals` from `tests/test_cli_fetch.py` here, import them back in that test, and teach `FakeSource._fetch_container` to serve `cid == "white"` from `white.json`.

`tests/test_diff.py`:
```python
import json
from pathlib import Path
import pytest
from tinkertune.core.bindings import BindingSet
from tinkertune.core import diff as D
from tinkertune.providers.interface import AdapterCapabilities
from tinkertune.providers.snapshot import read_snapshot
from tinkertune.state.paths import StatePaths

FIX = Path(__file__).resolve().parent / "fixtures"
SRC_CAPS = AdapterCapabilities(frozenset({"source"}), frozenset({"playlist"}), frozenset({"top_tracks", "saved", "recently_played", "container_recency"}), False)
LIB_CAPS = AdapterCapabilities(frozenset({"library"}), frozenset({"crate", "library"}), frozenset({"artist_affinity"}), False)


def _snap(path, identity, role, is_pair_source=True, tags=()):
    meta, recs = read_snapshot(path)
    return D.ContainerSnap(identity=identity, role=role, provider=identity.split(":")[0], noun=meta.get("container_noun", "playlist"),
                           container_id=identity.split(":", 1)[1], name=meta.get("container_name", identity), meta=meta, records=recs,
                           content_hash=meta["content_hash"], fetched_at=meta["fetched_at"], tag_values=tuple(tags), is_pair_source=is_pair_source)


@pytest.fixture
def mixxx_snapshot(tmp_path):
    """The 16-track crate through the real Mixxx adapter over the fake executable."""
    from tinkertune.config.records import ProviderConfig
    from tinkertune.providers.mixxx import create
    import os
    os.environ["MIXXLIB_FAKE_DIR"] = str(FIX / "mixxxlib")
    os.environ["MIXXXLIB_FAKE_DIR"] = str(FIX / "mixxxlib")
    a = create(ProviderConfig("n", "mixxx", "mixxx", ("library",), ("crate", "library"), mixxxlib_path=str(FIX.parent / "bin" / "mixxxlib")), "library")
    snap = a.fetch_container("crate", "1")
    return D.ContainerSnap("mixxx:1", "library", "mixxx", "crate", "1", snap.name, snap.meta, [r.to_dict() for r in snap.records],
                           "sha256:x", "2026-10-01T00:00:00Z", (), True)


def _signals():
    out, hashes = {}, {}
    for name in ("top-long", "top-medium", "top-short", "saved", "recent"):
        meta, recs = read_snapshot(FIX / "spotify" / "signals" / f"{name}.json")
        out[name], hashes[name] = recs, meta["content_hash"]
    return out, hashes


def test_pair_diff_shape_and_counts(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    s = doc["summary"]
    assert doc["_meta"]["schema"] == 2 and doc["_meta"]["library"] == "mixxx:1"
    assert s["source_records"] == 18 and s["library_rows"] == 16 and s["source_only"] + s["both"] == s["source_tracks"]
    assert s["per_container"]["spotify:3QxQjPKOLDbjtJRUEe7VLi"]["gap"] == s["source_only"]
    songs = {e["identity"]: e for e in doc["songs"]}
    both = [e for e in songs.values() if e["direction"] == "both"]
    assert both and all(e["playable_in"] == ["mixxx:1"] and e["library_item_ids"] for e in both)
    lib_only = [e for e in songs.values() if e["direction"] == "library_only"]
    assert lib_only and all(e["identity"].startswith("mixxx:") and e["score"] is None and e["wanted_in"] == [] for e in lib_only)
    ordered = [e for e in doc["songs"] if e["score"]]
    assert ordered == sorted(ordered, key=lambda e: (["A", "B", "C", "D"].index(e["score"]["tier"]), -e["score"]["score"], e["isrc"] or "~" + e["identity"]))
    assert all(e["bpm"] == 140.0 for e in both if e["library_records"][0]["bpm"]) and doc["_meta"]["score_basis"]["signals_available"]


def test_mapping_container_songs_are_wanted_and_tagged(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    white = _snap(FIX / "spotify" / "white.json", "spotify:white", "source", is_pair_source=False, tags=("color/white",))
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src, white], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    songs = {e["identity"]: e for e in doc["songs"]}
    only = songs["isrc:ZZWHITE00001"]
    assert only["wanted_in"] == ["spotify:white"] and only["tags"] == ["color/white"] and only["direction"] == "source_only" and only["score"]
    shared = [e for e in songs.values() if set(e["wanted_in"]) == {"spotify:3QxQjPKOLDbjtJRUEe7VLi", "spotify:white"}]
    assert len(shared) == 2 and all(e["tags"] == ["color/white"] for e in shared)
    assert doc["summary"]["per_container"]["spotify:white"]["wanted"] == 3


def test_earliest_added_at_across_wanted_containers(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    white = _snap(FIX / "spotify" / "white.json", "spotify:white", "source", is_pair_source=False, tags=("color/white",))
    for r in white.records[:2]:
        r["added_at"] = "2020-01-01T00:00:00Z"
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src, white], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    shared = [e for e in doc["songs"] if "spotify:white" in e["wanted_in"] and len(e["wanted_in"]) == 2]
    assert all(e["added_at"] == "2020-01-01T00:00:00Z" for e in shared)


def test_exclusions_and_freeze(mixxx_snapshot):
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source")
    sig, hashes = _signals()
    first = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    victim = next(e for e in first["songs"] if e["direction"] == "source_only")
    owner = {victim["identity"]: {"exclude": True, "status": "missing"}}
    second = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, {}, {}, SRC_CAPS, LIB_CAPS, BindingSet([]), owner, first, today=None)
    e = next(e for e in second["songs"] if e["identity"] == victim["identity"])
    assert e["excluded"] is True and second["summary"]["excluded"] == 1
    assert e["score"] == victim["score"] and second["_meta"]["frozen_scores"] is True


def test_load_container_and_write_read(tmp_path):
    paths = StatePaths(tmp_path)
    from tinkertune.config.records import ContainerRef, ProviderConfig
    ref = ContainerRef(ProviderConfig("n", "spotify", "spotify", ("source",), ("playlist",)), "playlist", "3QxQjPKOLDbjtJRUEe7VLi")
    from tinkertune.errors import UsageError
    with pytest.raises(UsageError, match="tinkertune fetch"):
        D.load_container(paths, ref, "source")
    import shutil
    dst = paths.snapshot_path("spotify", "playlist", ref.container_id)
    dst.parent.mkdir(parents=True)
    shutil.copy(FIX / "spotify" / "playlist.json", dst)
    snap = D.load_container(paths, ref, "source")
    assert snap.identity == "spotify:3QxQjPKOLDbjtJRUEe7VLi" and len(snap.records) == 18
    D.write_diff(paths, "p", {"_meta": {"schema": 2}, "songs": []})
    assert D.read_diff(paths, "p")["_meta"]["schema"] == 2
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_bindings.py tests/test_diff.py -v` → FAIL.

- [ ] **Step 3: Implement `core/bindings.py`**

```python
"""Bindings are notes (§8): the owner's statement that a source item and a library item are the same
recording (`match`) or deliberately not (`notMatch`). They win every run (§9.2)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.config.records import BindingConfig


@dataclass(frozen=True)
class BindingRule:
    kind: str                       # match | notMatch
    source_item_id: str             # provider track id, or "isrc:<ISRC>"
    library_item_ids: tuple[str, ...]


class BindingSet:
    def __init__(self, rules: Iterable[BindingRule]):
        self.rules = list(rules)

    @classmethod
    def from_config(cls, bindings: "list[BindingConfig]") -> "BindingSet":
        return cls(BindingRule(b.kind, b.source_item_id, tuple(b.library_item_ids)) for b in bindings)

    def _keys(self, isrc: str | None, provider_item_ids: Iterable[str]) -> set[str]:
        keys = set(provider_item_ids)
        if isrc:
            keys.add(f"isrc:{isrc}")
        return keys

    def override_for(self, isrc: str | None, provider_item_ids: Iterable[str]) -> tuple[str, ...]:
        keys = self._keys(isrc, provider_item_ids)
        out: list[str] = []
        for r in self.rules:
            if r.kind == "match" and r.source_item_id in keys:
                out.extend(i for i in r.library_item_ids if i not in out)
        return tuple(out)

    def rejected_ids_for(self, isrc: str | None, provider_item_ids: Iterable[str]) -> set[str]:
        keys = self._keys(isrc, provider_item_ids)
        return {i for r in self.rules if r.kind == "notMatch" and r.source_item_id in keys for i in r.library_item_ids}
```

- [ ] **Step 4: Implement `core/diff.py`**

```python
"""normalize → match → diff → score over on-disk snapshots, per pair (§9.1–9.3). Pure: reads files, writes only diff.json."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tinkertune.core.bindings import BindingSet
from tinkertune.core.match import DiffResult, LibraryGroup, LogicalTrack, collapse_source, compute_diff, group_library, record_norm
from tinkertune.core.score import (SignalIndex, affinity_points, artist_affinity_table, artist_display_names, available_signals,
                                   order_key, recency_percentiles, score_track)
from tinkertune.errors import UsageError
from tinkertune.providers.snapshot import read_snapshot, utcnow_iso
from tinkertune.state.atomic import atomic_write_text
from tinkertune.state.paths import StatePaths

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.config.records import ContainerRef
    from tinkertune.providers.interface import AdapterCapabilities

SCHEMA = 2


@dataclass
class ContainerSnap:
    identity: str                       # "<provider>:<containerId>"
    role: str                           # source | library
    provider: str
    noun: str
    container_id: str
    name: str
    meta: dict[str, Any]
    records: list[dict[str, Any]]
    content_hash: str
    fetched_at: str
    tag_values: tuple[str, ...] = ()
    is_pair_source: bool = False


def load_container(paths: StatePaths, ref: "ContainerRef", role: str, tag_values: tuple[str, ...] = (), is_pair_source: bool = False) -> ContainerSnap:
    p = paths.snapshot_path(ref.provider.name, ref.noun, ref.container_id)
    if not p.exists():
        raise UsageError(f"no {role} snapshot for {ref.provider.name}:{ref.noun} {ref.container_id!r} at {p.relative_to(paths.root)}; run `tinkertune fetch` first")
    meta, recs = read_snapshot(p)
    return ContainerSnap(f"{ref.provider.name}:{ref.container_id}", role, ref.provider.name, ref.noun, ref.container_id,
                         meta.get("container_name") or ref.container_id, meta, recs, meta.get("content_hash", ""), meta.get("fetched_at", ""),
                         tuple(tag_values), is_pair_source)


def load_signals(paths: StatePaths, provider: str) -> tuple[dict[str, list[dict]], dict[str, str]]:
    snaps, hashes = {}, {}
    d = paths.signals_dir(provider)
    if d.exists():
        for p in sorted(d.glob("*.json")):
            meta, recs = read_snapshot(p)
            snaps[p.stem], hashes[p.stem] = recs, meta.get("content_hash", "")
    return snaps, hashes


def _lib_view(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("provider_item_id", "local_path", "filetype", "bpm", "key", "added_at", "title")}


@dataclass
class _Wanted:
    track: LogicalTrack
    containers: list[str] = field(default_factory=list)
    tags: set[str] = field(default_factory=set)
    added_ats: list[str] = field(default_factory=list)
    position: int | None = None


def _merge_wanted(wanted: list[ContainerSnap]) -> dict[str, _Wanted]:
    """One logical track per identity across every wanted container; the pair source's record is retained when present."""
    out: dict[str, _Wanted] = {}
    for snap in sorted(wanted, key=lambda s: not s.is_pair_source):
        for t in collapse_source(snap.records):
            w = out.get(t.identity)
            if w is None:
                out[t.identity] = w = _Wanted(track=t)
            else:
                for pid in t.provider_item_ids:
                    if pid not in w.track.provider_item_ids:
                        w.track.provider_item_ids.append(pid)
                w.track.records.extend(t.records)
            w.containers.append(snap.identity)
            w.tags.update(snap.tag_values)
            w.added_ats.extend(r.get("added_at") for r in t.records if r.get("added_at"))
            if snap.is_pair_source and w.position is None:
                w.position = t.position
    return out


def compute_pair_diff(pair_id: str, wanted: list[ContainerSnap], library: ContainerSnap, signals: dict[str, list[dict]],
                      signal_hashes: dict[str, str], source_caps: "AdapterCapabilities", library_caps: "AdapterCapabilities | None",
                      bindings: BindingSet, owner_state: dict[str, dict[str, Any]], previous: dict[str, Any] | None, today: date | None) -> dict[str, Any]:
    log: list[str] = []
    merged = _merge_wanted(wanted)
    source_tracks = [w.track for w in merged.values()]
    library_groups = group_library(library.records)
    lib_by_id = {str(r["provider_item_id"]): r for r in library.records}
    excluded = {ident for ident, st in owner_state.items() if st.get("exclude") is True}
    result: DiffResult = compute_diff(source_tracks, library_groups, bindings, excluded, today=today)

    available = available_signals(source_caps, library_caps)
    index = SignalIndex.build(signals)
    dedup_lib = [g.retained for g in library_groups.values()]
    affinity = artist_affinity_table(dedup_lib)
    names = artist_display_names(library.records)
    max_aff = max(affinity.values(), default=0)
    earliest = {ident: min(w.added_ats) if w.added_ats else None for ident, w in merged.items()}
    pct = recency_percentiles(list(earliest.values()))
    prev_scores: dict[str, Any] = {}
    if previous:
        prev_scores = {e["identity"]: e["score"] for e in previous.get("songs", []) if e.get("score")}
        log.append(f"--freeze-scores: reusing {len(prev_scores)} scores from the previous diff.json")
    src_provider = wanted[0].provider

    def score_for(t: LogicalTrack) -> dict[str, Any]:
        if t.identity in prev_scores:
            return prev_scores[t.identity]
        ea = earliest.get(t.identity)
        return score_track(t, index, affinity, max_aff, pct.get(ea) if ea else None, available, src_provider, affinity_names=names).to_dict()

    def entry(t: LogicalTrack, direction: str, via: str, lib_ids: list[str], score: dict | None, excluded_flag: bool = False) -> dict[str, Any]:
        w = merged[t.identity]
        r = t.retained
        recs = [_lib_view(lib_by_id[i]) for i in lib_ids if i in lib_by_id]
        return {
            "identity": t.identity, "isrc": t.isrc, "norm_key": t.norm_key, "title": t.title,
            "artists": [{"name": a.get("name"), "provider_artist_id": a.get("provider_artist_id")} for a in (r.get("artists") or [])],
            "album": r.get("album"), "duration_ms": r.get("duration_ms"), "added_at": earliest.get(t.identity), "position": w.position,
            "provider": t.provider, "provider_item_ids": list(t.provider_item_ids), "library_item_ids": list(lib_ids), "library_records": recs,
            "wanted_in": list(dict.fromkeys(w.containers)), "playable_in": [library.identity] if lib_ids else [], "direction": direction, "via": via,
            "tags": sorted(w.tags), "score": score, "excluded": excluded_flag,
            "bpm": next((x["bpm"] for x in recs if x.get("bpm")), None), "key": next((x["key"] for x in recs if x.get("key")), None),
        }

    songs: list[dict[str, Any]] = []
    for t in result.source_only:
        songs.append(entry(t, "source_only", "", [], score_for(t)))
    for m in result.both:
        songs.append(entry(m.track, "both", m.via, m.library_item_ids, score_for(m.track)))
    for t in result.excluded_source:
        songs.append(entry(t, "source_only", "", [], score_for(t), excluded_flag=True))
    songs.sort(key=lambda e: order_key(e["score"]["score"], e["score"]["tier"], e["isrc"], e["identity"]))

    def lib_entry(g: LibraryGroup, excluded_flag: bool = False) -> dict[str, Any]:
        r = g.retained
        ids = sorted(g.item_ids, key=lambda v: (0, int(v)) if v.isdigit() else (1, v))
        recs = [_lib_view(x) for x in g.records]
        return {"identity": f"{library.provider}:{ids[0]}", "isrc": None, "norm_key": g.norm_key, "title": g.title,
                "artists": [{"name": a.get("name"), "provider_artist_id": a.get("provider_artist_id")} for a in (r.get("artists") or [])],
                "album": r.get("album"), "duration_ms": r.get("duration_ms"), "added_at": r.get("added_at"), "position": None,
                "provider": library.provider, "provider_item_ids": [], "library_item_ids": ids, "library_records": recs,
                "wanted_in": [], "playable_in": [library.identity], "direction": "library_only", "via": "", "tags": [], "score": None,
                "excluded": excluded_flag, "bpm": next((x["bpm"] for x in recs if x.get("bpm")), None), "key": next((x["key"] for x in recs if x.get("key")), None)}
    lib_only = sorted((lib_entry(g) for g in result.library_only), key=lambda e: e["norm_key"])
    lib_only += [lib_entry(g, True) for g in result.excluded_library]
    songs.extend(lib_only)

    per_container: dict[str, dict[str, int]] = {}
    for snap in wanted:
        in_it = [e for e in songs if snap.identity in e["wanted_in"] and not e["excluded"]]
        playable = sum(1 for e in in_it if e["playable_in"])
        per_container[snap.identity] = {"wanted": len(in_it), "playable": playable, "gap": len(in_it) - playable}

    artists_out = {}
    for norm, n in sorted(affinity.items()):
        pts, _ = affinity_points(frozenset({norm}), affinity, max_aff)
        artists_out[norm] = {"name": names.get(norm, norm), "library_count": n, "affinity_points": round(pts, 1)}

    containers_meta = {}
    for snap in [*wanted, library]:
        containers_meta[snap.identity] = {"role": snap.role, "provider": snap.provider, "noun": snap.noun, "container_id": snap.container_id,
                                          "name": snap.name, "snapshot_hash": snap.content_hash, "fetched_at": snap.fetched_at,
                                          "is_pair_source": snap.is_pair_source, "tag_values": list(snap.tag_values),
                                          "record_count": len(snap.records),
                                          "meta": {k: v for k, v in snap.meta.items() if k not in ("schema", "source", "fetched_at", "record_count", "content_hash", "missing_paths")}}
    return {
        "_meta": {"schema": SCHEMA, "pair": pair_id, "computed_at": utcnow_iso(), "containers": containers_meta, "library": library.identity,
                  "signal_hashes": signal_hashes, "signals_loaded": sorted(index.present),
                  "score_basis": {"provider": src_provider, "signals_available": [s.name for s in available]}, "frozen_scores": bool(prev_scores)},
        "summary": {"source_records": sum(len(s.records) for s in wanted), "source_tracks": len(source_tracks), "library_rows": len(library.records),
                    "library_tracks": len(library_groups), "source_only": len(result.source_only), "both": len(result.both),
                    "library_only": len(result.library_only), "excluded": len(result.excluded_source) + len(result.excluded_library),
                    "near_misses": len(result.near_misses), "no_isrc": sum(1 for t in source_tracks if not t.isrc), "per_container": per_container},
        "songs": songs, "near_misses": result.near_misses, "artists": artists_out, "log": log,
    }


def write_diff(paths: StatePaths, pair_id: str, doc: dict[str, Any]) -> Path:
    p = paths.diff_path(pair_id)
    atomic_write_text(p, json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return p


def read_diff(paths: StatePaths, pair_id: str) -> dict[str, Any] | None:
    p = paths.diff_path(pair_id)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
```

`core/diff.py` imports `providers.snapshot` and `state.*` at runtime. The independence test (Task 25) forbids provider and backend **names** in `core/`, not these neutral modules; it also forbids `tinkertune.providers.spotify|mixxx` and `tinkertune.backends` imports anywhere in `core/`.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_bindings.py tests/test_diff.py tests/test_match.py tests/test_cli_fetch.py -v` → PASS.

- [ ] **Step 6: Commit**

```bash
git add src/tinkertune/core/bindings.py src/tinkertune/core/diff.py tests/fixtures tests/test_bindings.py tests/test_diff.py tests/test_cli_fetch.py
git commit -m "feat(core): bindings from notes and the per-pair diff over every wanted container

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 19: Renderers, the write-plan builder and the sync report

**Files:**
- Create: `src/tinkertune/core/render.py`, `src/tinkertune/core/report.py`
- Modify: `src/tinkertune/core/plan.py` (add `build_plan`, `Desired`, `PlanInputs`), `src/tinkertune/state/index.py` (add `set_field`, `details_hash` handling)
- Test: `tests/test_render.py`, `tests/test_build_plan.py`

**Interfaces:**
- Produces:
  - `render.sync_details_html(entry: dict, links: list[dict], validate_flagged: bool) -> str`, `render.song_body_html(entry) -> str`, `render.last_sync_html(report: "SyncReport") -> str`, `render.validation_html(findings: list[dict]) -> str`, `render.song_title(entry) -> str`, `render.album_title(name, artists) -> str`.
  - `plan.Desired(ref, title, body, attributes, memberships, children, details)` where `details` is the Sync details HTML for songs (else `None`); `plan.PlanInputs(diffs, current, index, config, today, now, validate_flagged, links)`; `plan.build_plan(inputs) -> tuple[list[Op], dict[Ref, Desired], PlanStats]` with `PlanStats(hand_edits: list[tuple[Ref, str, Any, Any]], tag_changes: list[tuple[Ref, list[str], list[str]]], status_advances: list[Ref], title_drift: list[tuple[Ref, str, str]], score_deltas: list[tuple[Ref, int|None, int|None]])`.
  - `report.SyncReport(dry_run)` with `add(section, line)`, `count(key, n=1)`, `from_plan(report: PlanReport, desired, stats, diffs, findings)`, `render() -> str`, `write(reports_dir, today) -> Path`.
  - `Index.set_field(ref, name, value)`; index entries gain `"details_hash"` and `"status"`.

- [ ] **Step 1: Write the failing tests**

`tests/test_render.py`:
```python
from tinkertune.core.render import album_title, song_body_html, song_title, sync_details_html

ENTRY = {"identity": "isrc:X", "isrc": "X", "title": "Majesty - CloZee Remix", "artists": [{"name": "Apashe", "provider_artist_id": "1"}],
         "album": {"name": "Majesty (CloZee Remix)"}, "direction": "source_only", "added_at": "2026-08-26T19:20:02Z", "wanted_in": ["spotify:pl"],
         "playable_in": [], "via": "", "library_records": [], "tags": ["color/white"],
         "score": {"score": 86, "tier": "A", "signals": {"top_tracks": {"fired": True, "best_rank": 7, "best_range": "long_term", "points": 34.5},
                                                          "saved": {"fired": False, "points": 0}}, "score_basis": {"provider": "spotify", "signals_available": ["top_tracks", "saved"], "weight_scale": 1.0}}}
LINKS = [{"url": "https://apashe.bandcamp.com/album/majesty", "release_title": "Majesty", "release_scope": "album", "source_type": "bandcamp",
          "price": "$7", "formats": ["aiff", "mp3"], "trust": 5, "quality": 5, "status": "candidate", "note": "Official."},
         {"url": "https://scam.example/x.mp3", "status": "rejected", "rejected_reason": "direct file link — no source page", "source_type": "other"}]


def test_titles():
    assert song_title(ENTRY) == "Apashe - Majesty (CloZee Remix)"
    assert album_title("Evasion", ["CloZee"]) == "CloZee - Evasion"


def test_sync_details_has_signal_and_sources_tables():
    html = sync_details_html(ENTRY, LINKS, validate_flagged=False)
    assert "Tier A" in html and "86" in html and "source-only" in html
    assert "<table" in html and "top tracks" in html and "#7 long_term" in html
    assert "Sources" in html and 'href="https://apashe.bandcamp.com/album/majesty"' in html and "$7" in html
    assert "Rejected (1)" in html and "direct file link" in html
    assert "color/white" in html
    assert sync_details_html(ENTRY, [], validate_flagged=True).count("validate") >= 1


def test_body_is_written_once_and_small():
    html = song_body_html(ENTRY)
    assert html.startswith("<h1>Apashe - Majesty (CloZee Remix)</h1>") and "Spotify" not in html and len(html) < 400
```

`tests/test_build_plan.py`:
```python
import json
from pathlib import Path
import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.backends.interface import LibrarySpec
from tinkertune.core import plan as P
from tinkertune.core.records import Ref
from tinkertune.core.values import CONTENT_TYPES
from tinkertune.state.index import Index
from tests.helpers import fake_project
from tests.test_diff import FIX, LIB_CAPS, SRC_CAPS, _signals, _snap

pytest_plugins = ["tests.test_diff"]


def _inputs(tmp_path, backend, diffs, flagged=frozenset(), links=None):
    from tinkertune.config.records import load_config
    cfg = load_config(backend)
    current = {t: backend.list(t) for t in CONTENT_TYPES}
    idx = Index.load(tmp_path / "index.json")
    return P.PlanInputs(diffs=diffs, current=current, index=idx, config=cfg, today="2026-10-09", now="2026-10-09T12:00:00Z",
                        validate_flagged=set(flagged), links=links or {}), idx


@pytest.fixture
def world(tmp_path, mixxx_snapshot):
    from tinkertune.core import diff as D
    from tinkertune.core.bindings import BindingSet
    root = fake_project(tmp_path)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    src = _snap(FIX / "spotify" / "playlist.json", "spotify:3QxQjPKOLDbjtJRUEe7VLi", "source", tags=())
    sig, hashes = _signals()
    doc = D.compute_pair_diff("world-bass", [src], mixxx_snapshot, sig, hashes, SRC_CAPS, LIB_CAPS, BindingSet([]), {}, None, today=None)
    return root, b, doc


def _apply(b, idx, ops, desired):
    from tinkertune.core.plan import IndexObserver
    return b.apply(ops, idx.known_ids(), IndexObserver(idx, desired))


def test_first_plan_creates_in_dependency_order(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, stats = P.build_plan(inputs)
    kinds = [op.ref.type for op in ops if isinstance(op, P.Create)]
    first_song = kinds.index("song")
    assert set(kinds[:first_song]) <= {"album", "artist", "source_container", "library_container"} and "song" not in kinds[:first_song]
    assert all(isinstance(op, P.Create) for op in ops), "an empty library needs only creates"
    song_ops = [op for op in ops if op.ref.type == "song"]
    one = next(op for op in song_ops if op.ref.identity.startswith("isrc:"))
    assert one.attributes["status"] in ("missing", "playable") and one.attributes["identity"] == one.ref.identity
    assert one.attributes["pair"] == ["world-bass"] and "spotifyTrackId" in one.attributes and one.memberships.album is not None
    assert [c.title for c in one.children] == ["Sync details", "Links"] and json.loads(one.children[1].content) == {"links": []}
    containers = [op for op in ops if op.ref.type.endswith("_container")]
    assert {op.attributes["providerRole"] for op in containers} == {"source", "library"} and all(op.attributes["pair"] == ["world-bass"] for op in containers)
    lib = next(op for op in containers if op.ref.type == "library_container")
    assert lib.attributes["formats"] and lib.attributes["sourceOnlyCount"] == doc["summary"]["source_only"]


def test_second_plan_over_unchanged_inputs_is_empty(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert ops2 == [] and stats2.hand_edits == []


def test_hand_edit_is_detected_and_overwritten(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes.get("score") is not None)
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "score"] + [("score", "1", False)]
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert len(ops2) == 1 and isinstance(ops2[0], P.SetSystemAttributes) and ops2[0].hand_edits == (("score", 1, song.attributes["score"]),)
    assert stats2.hand_edits == [(song.ref, "score", 1, song.attributes["score"])]


def test_owner_attributes_and_body_are_never_in_an_update(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    n = b.notes[song.note_id]
    n.labels += [("ownerTag", "fav", False), ("statusNote", "mine", False)]
    n.content = "<p>owner prose</p>"
    doc2 = json.loads(json.dumps(doc))
    for e in doc2["songs"]:
        if e["identity"] == song.identity:
            e["score"]["score"] += 1
    inputs2, _ = _inputs(tmp_path, b, [doc2])
    ops2, desired2, _ = P.build_plan(inputs2)
    _apply(b, idx, ops2, desired2)
    after = b.find("song", song.identity)
    assert after.attributes["ownerTag"] == ["fav"] and after.attributes["statusNote"] == "mine" and b.notes[after.note_id].content == "<p>owner prose</p>"


def test_mapped_tags_add_and_remove_leave_owner_tags(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.note_id].labels.append(("ownerTag", "keep", False))
    doc2 = json.loads(json.dumps(doc))
    next(e for e in doc2["songs"] if e["identity"] == song.identity)["tags"] = ["color/white"]
    inputs2, _ = _inputs(tmp_path, b, [doc2])
    ops2, desired2, stats2 = P.build_plan(inputs2)
    _apply(b, idx, ops2, desired2)
    assert b.find("song", song.identity).attributes["tag"] == ["color/white"] and stats2.tag_changes == [(song.ref, [], ["color/white"])]
    inputs3, _ = _inputs(tmp_path, b, [doc])
    ops3, desired3, stats3 = P.build_plan(inputs3)
    _apply(b, idx, ops3, desired3)
    after = b.find("song", song.identity)
    assert "tag" not in after.attributes and after.attributes["ownerTag"] == ["keep"] and stats3.tag_changes == [(song.ref, ["color/white"], [])]


def test_sync_advances_to_playable_and_reports(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    song = next(s for s in b.list("song") if s.attributes["status"] == "playable" and s.identity.startswith("isrc:"))
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "acquired", False)]
    inputs2, _ = _inputs(tmp_path, b, [doc])
    ops2, _, stats2 = P.build_plan(inputs2)
    assert [op for op in ops2 if isinstance(op, P.SetStatus)] == [P.SetStatus(song.ref, "playable", "agent", {}, "row found in library container mixxx:1")]
    assert stats2.status_advances == [song.ref]


def test_validate_flag_tags_invalid(world, tmp_path):
    root, b, doc = world
    victim = doc["songs"][0]["identity"]
    inputs, idx = _inputs(tmp_path, b, [doc], flagged={victim})
    ops, _, _ = P.build_plan(inputs)
    op = next(op for op in ops if op.ref.identity == victim)
    assert "tinkertune/invalid" in op.attributes["tag"]


def test_album_name_adoption_onto_id_based_note(world, tmp_path):
    root, b, doc = world
    inputs, idx = _inputs(tmp_path, b, [doc])
    ops, desired, _ = P.build_plan(inputs)
    _apply(b, idx, ops, desired)
    albums = b.list("album")
    id_based = next(a for a in albums if not a.identity.startswith("name:"))
    doc2 = json.loads(json.dumps(doc))
    for e in doc2["songs"]:
        if e["album"] and e["album"].get("provider_album_id") == id_based.identity.split(":", 1)[1]:
            e["album"]["provider_album_id"] = None            # same album seen from a provider without ids
    inputs2, _ = _inputs(tmp_path, b, [doc2])
    ops2, _, _ = P.build_plan(inputs2)
    assert not any(isinstance(op, P.Create) and op.ref.type == "album" for op in ops2), "the name-only album is adopted onto the id-based note"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_render.py tests/test_build_plan.py -v` → FAIL.

- [ ] **Step 3: Implement `core/render.py`**

```python
"""System-rendered content (§5.1, §5.3): the Sync details note, the creation-time body, the dashboard text widgets.
Trilium text notes are HTML; the Fake stores the same string."""
from __future__ import annotations

import html
from typing import TYPE_CHECKING, Any

from tinkertune.core.normalize import display_title

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.core.report import SyncReport

_LABELS = {"top_tracks": "top tracks", "artist_affinity": "artist affinity", "saved": "saved", "recently_played": "recently played",
           "container_recency": "container recency"}


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def first_artist(entry: dict[str, Any]) -> str:
    arts = entry.get("artists") or []
    return (arts[0].get("name") if arts else "") or "Unknown"


def song_title(entry: dict[str, Any]) -> str:
    return f"{first_artist(entry)} - {display_title(entry.get('title') or 'Untitled')}"


def album_title(name: str, artists: list[str]) -> str:
    return f"{', '.join(artists) or 'Unknown'} - {name}"


def song_body_html(entry: dict[str, Any]) -> str:
    """Written once at creation, never again (§6.1)."""
    direction = (entry.get("direction") or "").replace("_", "-")
    return f"<h1>{_e(song_title(entry))}</h1><p>{_e(entry.get('title'))} · {direction or 'unknown'}. Notes below are yours; the tool never edits this note's body.</p>"


def signal_table(score: dict[str, Any] | None) -> str:
    if not score:
        return ""
    rows = []
    for name, sig in (score.get("signals") or {}).items():
        fired = "yes" if sig.get("fired") else "no"
        if name == "top_tracks" and sig.get("fired"):
            detail = f"#{sig.get('best_rank')} {sig.get('best_range')}"
        elif name == "artist_affinity" and sig.get("fired"):
            detail = f"{sig.get('artist')} ({sig.get('library_count')} in library)"
        elif name == "container_recency" and sig.get("fired"):
            detail = f"p{int(round((sig.get('percentile') or 0) * 100))}"
        else:
            detail = "—"
        rows.append(f"<tr><td>{_e(_LABELS.get(name, name))}</td><td>{fired}</td><td>{_e(detail)}</td><td>{_e(sig.get('points', 0))}</td></tr>")
    return "<table><thead><tr><th>signal</th><th>fired</th><th>detail</th><th>pts</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"


def sources_table(links: list[dict[str, Any]]) -> str:
    entries = [l for l in links if isinstance(l, dict)]
    cands = [l for l in entries if l.get("status") == "candidate"]
    rejected = [l for l in entries if l.get("status") == "rejected"]
    out = []
    if cands:
        out.append(f"<h3>Sources — {len(cands)} candidate{'s' if len(cands) != 1 else ''}</h3>")
        out.append("<table><thead><tr><th></th><th>buy from</th><th>scope</th><th>price</th><th>formats</th><th>trust</th><th>quality</th></tr></thead><tbody>")
        for i, l in enumerate(cands, start=1):
            label = l.get("release_title") or l.get("source_type") or l.get("url")
            out.append(f"<tr><td>{'<b>1</b>' if i == 1 else i}</td><td><a href=\"{_e(l.get('url'))}\">{_e(label)}</a></td>"
                       f"<td>{_e(l.get('release_scope'))} · {_e(l.get('source_type'))}</td><td>{_e(l.get('price'))}</td>"
                       f"<td>{_e(' '.join(l.get('formats') or []))}</td><td>{_e(l.get('trust'))}</td><td>{_e(l.get('quality'))}</td></tr>")
        out.append("</tbody></table>")
        notes = [(i, l.get("note")) for i, l in enumerate(cands, start=1) if (l.get("note") or "").strip()]
        if notes:
            out.append("<ol>" + "".join(f"<li>{_e(n)}</li>" for _, n in notes) + "</ol>")
    if rejected:
        out.append(f"<p><b>Rejected ({len(rejected)})</b> — kept so they are not re-proposed</p><ul>")
        for l in rejected:
            label = l.get("release_title") or l.get("source_type") or l.get("url")
            out.append(f"<li><s><a href=\"{_e(l.get('url'))}\">{_e(label)}</a></s> — {_e(l.get('rejected_reason') or 'no reason recorded')}</li>")
        out.append("</ul>")
    return "".join(out)


def sync_details_html(entry: dict[str, Any], links: list[dict[str, Any]], validate_flagged: bool) -> str:
    score = entry.get("score")
    direction = (entry.get("direction") or "").replace("_", "-")
    parts = []
    if score:
        head = f"<b>Tier {_e(score['tier'])}</b> · score {_e(score['score'])} · {direction}"
        if entry.get("added_at"):
            head += f" · added {_e(entry['added_at'][:10])}"
        parts.append(f"<p>{head}</p>" + signal_table(score))
    else:
        recs = entry.get("library_records") or []
        fts = sorted({(r.get("filetype") or "?").upper() for r in recs})
        parts.append(f"<p><b>In library</b> · {direction} · {len(recs)} row(s) · {_e(' / '.join(fts) or '—')}</p>")
    if entry.get("wanted_in"):
        parts.append("<p>wanted in: " + ", ".join(_e(c) for c in entry["wanted_in"]) + (f" · tags: {_e(', '.join(entry.get('tags') or []))}" if entry.get("tags") else "") + "</p>")
    if entry.get("via"):
        parts.append(f"<p>match evidence: {_e(entry['via'])} → library rows {_e(', '.join(entry.get('library_item_ids') or []))}</p>")
    if validate_flagged:
        parts.append("<p><b>validate</b> reported a finding on this note; see the Validation findings widget.</p>")
    src = sources_table(links)
    if src:
        parts.append(src)
    return "".join(parts)


def last_sync_html(report: "SyncReport") -> str:
    lines = [f"<li>{_e(k)}: {_e(v)}</li>" for k, v in sorted(report.counts.items())]
    return f"<p>Last sync: {_e(report.stamp)}{' (dry run)' if report.dry_run else ''}</p><ul>{''.join(lines)}</ul>"


def validation_html(findings: list[dict[str, Any]]) -> str:
    if not findings:
        return "<p>No findings.</p>"
    items = "".join(f"<li>{_e(f.get('ref') or f.get('path'))}: [{_e(f.get('check'))}] {_e(f.get('message'))}</li>" for f in findings[:200])
    more = f"<p>… and {len(findings) - 200} more</p>" if len(findings) > 200 else ""
    return f"<p>{len(findings)} finding(s)</p><ul>{items}</ul>{more}"
```

- [ ] **Step 4: Implement `core/report.py`**

```python
"""The sync report (§4.2, §8): derived from the applied plan, written to reports/<date>-sync.md and the Last sync widget."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tinkertune.core.plan import Create, OpResult, PlanReport, SetStatus, SetSystemAttributes, describe_line, summary
from tinkertune.state.atomic import atomic_write_text


class SyncReport:
    def __init__(self, dry_run: bool = False):
        self.dry_run = dry_run
        self.stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.sections: dict[str, list[str]] = {}
        self.counts: dict[str, int] = {}

    def add(self, section: str, line: str) -> None:
        self.sections.setdefault(section, []).append(line)

    def count(self, key: str, n: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + n

    def from_plan(self, applied: PlanReport, stats: Any, diffs: list[dict[str, Any]], findings: list[dict[str, Any]]) -> "SyncReport":
        for action, n in summary(applied).items():
            if n:
                self.counts[action] = n
        for r in applied:
            if r.action in ("created", "updated", "refused"):
                self.add("Operations", describe_line(r))
        for ref, key, old, new in stats.hand_edits:
            self.add("Overwritten owner edits", f"{ref.type} {ref.identity} `{key}`: {old!r} → {new!r}")
        for ref, old, new in stats.tag_changes:
            self.add("Mapped tags", f"{ref.identity}: {old} → {new}")
        for ref in stats.status_advances:
            self.add("Status advanced by sync", f"{ref.identity} → playable (row found in the library container)")
        for ref, old, new in stats.title_drift:
            self.add("Title drift", f"{ref.identity}: {old!r} → {new!r} (title kept; renaming is yours)")
        for ref, old, new in stats.score_deltas:
            self.add("Score deltas", f"{ref.identity}: {old} → {new}")
        for d in diffs:
            s = d["summary"]
            self.add("Diff", f"pair {d['_meta']['pair']}: {s['source_only']} source-only · {s['both']} both · {s['library_only']} library-only · "
                             f"{s['excluded']} excluded · {s['near_misses']} near-misses")
            for cid, c in s["per_container"].items():
                self.add("Diff", f"  {cid}: wanted {c['wanted']} · playable {c['playable']} · gap {c['gap']}")
            for nm in d["near_misses"]:
                self.add("Near misses (human adjudication)", f"{nm['source_title']!r} by {', '.join(nm['source_artists'])} vs library rows "
                                                             f"{nm['library_item_ids']} {nm['library_title']!r} by {', '.join(nm['library_artists'])}")
            for line in d.get("log", []):
                self.add("Diff log", line)
        for f in findings:
            self.add("Validate findings", f"{f.get('ref') or f.get('path')}: [{f['check']}] {f['message']}")
        self.counts["validate findings"] = len(findings)
        return self

    def render(self) -> str:
        out = [f"# sync report — {self.stamp}" + ("  (DRY RUN)" if self.dry_run else ""), ""]
        out += [f"- {k}: {v}" for k, v in sorted(self.counts.items())] or ["- nothing to do"]
        for section, lines in self.sections.items():
            out += ["", f"## {section}", ""] + [f"- {l}" for l in lines]
        return "\n".join(out) + "\n"

    def write(self, reports_dir: Path, today: str) -> Path:
        path = reports_dir / f"{today}-sync.md"
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        atomic_write_text(path, existing + ("\n---\n\n" if existing else "") + self.render())
        return path
```

- [ ] **Step 5: Implement `build_plan` in `core/plan.py`**

Append to `core/plan.py`:
```python
# ── the builder (§9.4) ──
import json as _json
from typing import TYPE_CHECKING

from tinkertune.core import values as V
from tinkertune.core.records import LIBRARY_REF, album_identity, artist_identity, container_identity
from tinkertune.core.render import album_title, song_body_html, song_title, sync_details_html
from tinkertune.core.state_machine import sync_advance_to_playable
from tinkertune.core.normalize import normalize_artists, normalize_title

if TYPE_CHECKING:  # pragma: no cover
    from tinkertune.config.records import LibraryConfig
    from tinkertune.state.index import Index

INVALID_TAG = "tinkertune/invalid"


@dataclass
class Desired:
    ref: Ref
    title: str
    body: str
    attributes: dict[str, Any]          # system + (for creates) owner defaults
    memberships: Memberships
    children: tuple[SystemChild, ...] = ()
    details: str | None = None          # Sync details HTML (songs)
    tags: list[str] = field(default_factory=list)


@dataclass
class PlanStats:
    hand_edits: list[tuple[Ref, str, Any, Any]] = field(default_factory=list)
    tag_changes: list[tuple[Ref, list[str], list[str]]] = field(default_factory=list)
    status_advances: list[Ref] = field(default_factory=list)
    title_drift: list[tuple[Ref, str, str]] = field(default_factory=list)
    score_deltas: list[tuple[Ref, Any, Any]] = field(default_factory=list)


@dataclass
class PlanInputs:
    diffs: list[dict[str, Any]]
    current: dict[str, list["Record"]]
    index: "Index"
    config: "LibraryConfig"
    today: str
    now: str
    validate_flagged: set[str] = field(default_factory=set)
    links: dict[str, list[dict[str, Any]]] = field(default_factory=dict)     # song identity → links (existing songs)


def _id_label(adapter: str, suffix: str) -> str:
    return f"{adapter}{suffix}"


def _adapter_of(config: "LibraryConfig", provider_name: str) -> str:
    p = config.providers.get(provider_name)
    return p.adapter if p else provider_name


def _details_hash(text: str) -> str:
    import hashlib
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_plan(inp: PlanInputs) -> tuple[list[Op], dict[Ref, Desired], PlanStats]:
    cfg, stats = inp.config, PlanStats()
    current: dict[Ref, "Record"] = {r.ref: r for t in inp.current for r in inp.current[t]}
    albums_by_norm_name = {normalize_title(r.attributes.get("albumName") or "", ()): r.identity
                           for r in inp.current.get("album", []) if not r.identity.startswith("name:")}
    desired: dict[Ref, Desired] = {}

    # ── containers ──
    for d in inp.diffs:
        pair_id = d["_meta"]["pair"]
        lib_identity = d["_meta"]["library"]
        for cid, c in d["_meta"]["containers"].items():
            t = "source_container" if c["role"] == "source" else "library_container"
            ref = Ref(t, cid)
            in_it = [e for e in d["songs"] if cid in (e["wanted_in"] if c["role"] == "source" else e["playable_in"])]
            attrs: dict[str, Any] = {"identity": cid, "provider": c["provider"], "providerRole": c["role"], "containerNoun": c["noun"],
                                     "containerId": c["container_id"], "containerName": c["name"], "pair": [pair_id],
                                     "trackCount": c["record_count"], "lastFetched": c["fetched_at"], "snapshotHash": c["snapshot_hash"]}
            m = c.get("meta") or {}
            if c["role"] == "source":
                adds = [e["added_at"] for e in in_it if e.get("added_at")]
                attrs.update({"distinctIsrcs": sum(1 for e in in_it if e["isrc"]), "duplicateReleases": max(0, c["record_count"] - len(in_it)),
                              "episodesSkipped": m.get("episodes_skipped"), "localFiles": m.get("local_files_skipped"),
                              "oldestAdded": min(adds) if adds else None, "newestAdded": max(adds) if adds else None})
                paired = (Ref("library_container", lib_identity),)
            else:
                fmts: dict[str, int] = {}
                for e in in_it:
                    for r in e["library_records"]:
                        fmts[r.get("filetype") or "?"] = fmts.get(r.get("filetype") or "?", 0) + 1
                s = d["summary"]
                attrs.update({"trackRows": m.get("row_count", c["record_count"]), "formats": [f"{k}={v}" for k, v in sorted(fmts.items())],
                              "missingBpm": sum(1 for e in in_it for r in e["library_records"] if not r.get("bpm")),
                              "pathsVerified": m.get("paths_verified"), "pathsMissing": m.get("paths_missing"),
                              "sourceOnlyCount": s["source_only"], "libraryOnlyCount": s["library_only"], "overlapCount": s["both"]})
                paired = tuple(Ref("source_container", x) for x, cc in d["_meta"]["containers"].items() if cc["role"] == "source" and cc["is_pair_source"])
            prev = desired.get(ref)
            if prev:
                attrs["pair"] = sorted(set(prev.attributes["pair"]) | {pair_id})
                paired = tuple(dict.fromkeys(prev.memberships.paired + paired))
            desired[ref] = Desired(ref, c["name"], f"<h1>{c['name']}</h1><p>{c['provider']} {c['noun']} {c['container_id']}. This note's body is yours.</p>",
                                   attrs, Memberships(paired=paired))

    # ── albums and artists (aggregated over every pair's songs) ──
    album_acc: dict[Ref, dict[str, Any]] = {}
    artist_acc: dict[Ref, dict[str, Any]] = {}
    for d in inp.diffs:
        for e in d["songs"]:
            provider = e["provider"]
            queued = e["direction"] == "source_only" and not e["excluded"]
            playable = bool(e["playable_in"])
            alb = e.get("album")
            if alb and alb.get("name"):
                ident = album_identity(provider, alb.get("provider_album_id"), alb["name"])
                if ident.startswith("name:") and normalize_title(alb["name"], ()) in albums_by_norm_name:
                    ident = albums_by_norm_name[normalize_title(alb["name"], ())]          # adoption (§6.1)
                a = album_acc.setdefault(Ref("album", ident), {"name": alb["name"], "provider": provider, "album_id": alb.get("provider_album_id"),
                                                               "release_date": alb.get("release_date"), "album_type": alb.get("album_type"),
                                                               "total_tracks": alb.get("total_tracks"), "cover_url": alb.get("cover_url"),
                                                               "artists": [], "known": 0, "queued": 0, "playable": 0})
                a["known"] += 1; a["queued"] += int(queued); a["playable"] += int(playable)
                for aa in (alb.get("artists") or e["artists"][:1]):
                    if aa.get("name") and aa["name"] not in [x["name"] for x in a["artists"]]:
                        a["artists"].append(aa)
            top = bool(((e.get("score") or {}).get("signals") or {}).get("top_tracks", {}).get("fired"))
            for art in e["artists"]:
                if not art.get("name"):
                    continue
                for part in [art["name"]] if art.get("provider_artist_id") else _split_artists(art["name"]):
                    ident = artist_identity(provider, art.get("provider_artist_id"), part)
                    r = artist_acc.setdefault(Ref("artist", ident), {"name": part.strip(), "provider": provider, "artist_id": art.get("provider_artist_id"),
                                                                     "queued": 0, "known": 0, "top": False, "library_count": 0, "affinity_points": 0.0})
                    r["known"] += 1; r["queued"] += int(queued); r["top"] = r["top"] or top
        for norm, info in (d.get("artists") or {}).items():
            ident = artist_identity(d["_meta"]["score_basis"]["provider"], None, info["name"])
            r = artist_acc.setdefault(Ref("artist", ident), {"name": info["name"], "provider": None, "artist_id": None, "queued": 0, "known": 0,
                                                             "top": False, "library_count": 0, "affinity_points": 0.0})
            r["library_count"], r["affinity_points"] = info["library_count"], info["affinity_points"]
    for ref, a in album_acc.items():
        adapter = _adapter_of(cfg, a["provider"])
        attrs = {"identity": ref.identity, "albumName": a["name"], "albumType": a["album_type"], "releaseDate": a["release_date"],
                 "totalTracks": a["total_tracks"], "knownTracks": a["known"], "coverUrl": a["cover_url"], "queuedTracks": a["queued"],
                 "playableTracks": a["playable"]}
        if a["album_id"]:
            attrs[_id_label(adapter, "AlbumId")] = a["album_id"]
        artist_refs = tuple(Ref("artist", artist_identity(a["provider"], aa.get("provider_artist_id"), aa["name"])) for aa in a["artists"])
        for aa, r in zip(a["artists"], artist_refs):
            artist_acc.setdefault(r, {"name": aa["name"], "provider": a["provider"], "artist_id": aa.get("provider_artist_id"), "queued": 0, "known": 0,
                                      "top": False, "library_count": 0, "affinity_points": 0.0})
        names = [aa["name"] for aa in a["artists"]]
        desired[ref] = Desired(ref, album_title(a["name"], names), f"<h1>{album_title(a['name'], names)}</h1><p>Lists only songs seen in a synced container, never a full tracklist.</p>",
                               attrs, Memberships(artists=artist_refs))
    for ref, r in artist_acc.items():
        attrs = {"identity": ref.identity, "artistName": r["name"], "libraryCount": r["library_count"], "affinityPoints": r["affinity_points"],
                 "isTopArtist": r["top"], "queuedCount": r["queued"]}
        if r["artist_id"] and r["provider"]:
            attrs[_id_label(_adapter_of(cfg, r["provider"]), "ArtistId")] = r["artist_id"]
        desired[ref] = Desired(ref, r["name"], f"<h1>{r['name']}</h1><p>This note's body is yours.</p>", attrs, Memberships())

    # ── songs (merged across pairs by identity) ──
    song_acc: dict[Ref, dict[str, Any]] = {}
    for d in inp.diffs:
        pair_id = d["_meta"]["pair"]
        lib_provider = d["_meta"]["containers"][d["_meta"]["library"]]["provider"]
        src_hash = {cid: c["snapshot_hash"] for cid, c in d["_meta"]["containers"].items()}
        for e in d["songs"]:
            ref = Ref("song", e["identity"])
            acc = song_acc.setdefault(ref, {"entry": e, "pairs": set(), "wanted": [], "playable": [], "tags": set(), "lib_provider": lib_provider, "hash": None})
            acc["pairs"].add(pair_id)
            acc["wanted"] += [c for c in e["wanted_in"] if c not in acc["wanted"]]
            acc["playable"] += [c for c in e["playable_in"] if c not in acc["playable"]]
            acc["tags"] |= set(e["tags"])
            if e.get("score") and (acc["entry"].get("score") is None or e["score"]["score"] > acc["entry"]["score"]["score"]):
                acc["entry"] = e
            acc["hash"] = src_hash.get(e["wanted_in"][0]) if e["wanted_in"] else src_hash.get(d["_meta"]["library"])
    for ref, acc in song_acc.items():
        e = acc["entry"]
        src_adapter = _adapter_of(cfg, e["provider"]) if e["wanted_in"] else None
        lib_adapter = _adapter_of(cfg, acc["lib_provider"])
        cur = current.get(ref)
        score = e.get("score")
        wanted, playable = bool(acc["wanted"]), bool(acc["playable"])
        direction = "both" if wanted and playable else ("source_only" if wanted else "library_only")
        tags = sorted(acc["tags"] | ({INVALID_TAG} if ref.identity in inp.validate_flagged else set()))
        alb = e.get("album") or {}
        attrs: dict[str, Any] = {
            "identity": ref.identity, "isrc": e["isrc"], "title": e["title"], "artistNames": [a["name"] for a in e["artists"] if a.get("name")],
            "albumName": alb.get("name"), "releaseDate": alb.get("release_date"), "durationMs": e["duration_ms"], "normKey": e["norm_key"],
            "bpm": e.get("bpm"), "key": e.get("key"), "direction": direction, "pair": sorted(acc["pairs"]), "addedAt": e.get("added_at"),
            "containerPosition": e.get("position"), "score": score["score"] if score else None, "tier": score["tier"] if score else None,
            "scoreBasis": _json.dumps(score["score_basis"], sort_keys=True, separators=(",", ":")) if score else None,
            "scoredAt": None, "snapshotHash": acc["hash"], "tag": tags,
        }
        if src_adapter and e["provider_item_ids"]:
            attrs[_id_label(src_adapter, "TrackId")] = e["provider_item_ids"]
            if alb.get("provider_album_id"):
                attrs[_id_label(src_adapter, "AlbumId")] = alb["provider_album_id"]
            artist_ids = [a["provider_artist_id"] for a in e["artists"] if a.get("provider_artist_id")]
            if artist_ids:
                attrs[_id_label(src_adapter, "ArtistId")] = artist_ids
        if e["library_item_ids"]:
            attrs[_id_label(lib_adapter, "TrackId")] = e["library_item_ids"]
            paths = [r["local_path"] for r in e["library_records"] if r.get("local_path")]
            if paths:
                attrs[_id_label(lib_adapter, "Path")] = paths
        if score:
            same = cur is not None and cur.attributes.get("score") == score["score"] and cur.attributes.get("tier") == score["tier"] \
                and cur.attributes.get("scoreBasis") == attrs["scoreBasis"] and cur.attributes.get("scoredAt")
            attrs["scoredAt"] = cur.attributes["scoredAt"] if same else inp.now
        album_ref = None
        if alb.get("name"):
            ident = album_identity(e["provider"], alb.get("provider_album_id"), alb["name"])
            if ident.startswith("name:") and normalize_title(alb["name"], ()) in albums_by_norm_name:
                ident = albums_by_norm_name[normalize_title(alb["name"], ())]
            album_ref = Ref("album", ident)
        artist_refs = []
        for art in e["artists"]:
            if not art.get("name"):
                continue
            for part in [art["name"]] if art.get("provider_artist_id") else _split_artists(art["name"]):
                artist_refs.append(Ref("artist", artist_identity(e["provider"], art.get("provider_artist_id"), part)))
        mem = Memberships(album=album_ref, artists=tuple(dict.fromkeys(artist_refs)),
                          wanted_in=tuple(Ref("source_container", c) for c in acc["wanted"]),
                          playable_in=tuple(Ref("library_container", c) for c in acc["playable"]))
        links = inp.links.get(ref.identity, [])
        details = sync_details_html({**e, "direction": direction, "wanted_in": acc["wanted"], "tags": tags}, links, ref.identity in inp.validate_flagged)
        if cur is None:
            attrs = {**attrs, "status": "playable" if playable else "missing", "exclude": False}
            children = (SystemChild("Sync details", details, "text/html"), SystemChild("Links", _json.dumps({"links": []}), "application/json"))
            desired[ref] = Desired(ref, song_title(e), song_body_html({**e, "direction": direction}), attrs, mem, children, details, tags)
        else:
            desired[ref] = Desired(ref, cur.title, "", attrs, mem, (), details, tags)
            if cur.attributes.get("title") not in (None, e["title"]):
                stats.title_drift.append((ref, cur.attributes.get("title"), e["title"]))
            if score and cur.attributes.get("score") is not None and cur.attributes.get("score") != score["score"]:
                stats.score_deltas.append((ref, cur.attributes.get("score"), score["score"]))

    # ── operations: creates in dependency order, then updates ──
    ops: list[Op] = []
    order = {t: i for i, t in enumerate(V.CONTENT_TYPES)}
    for ref in sorted((r for r in desired if r not in current), key=lambda r: (order[r.type], r.identity)):
        dz = desired[ref]
        ops.append(Create(ref, dz.title, dz.body, dz.attributes, dz.memberships, dz.children))
    for ref in sorted((r for r in desired if r in current), key=lambda r: (order[r.type], r.identity)):
        dz, cur = desired[ref], current[ref]
        want = V.canonical_attributes(ref.type, V.system_attributes(ref.type, dz.attributes))
        have = V.canonical_attributes(ref.type, V.system_attributes(ref.type, cur.attributes))
        entry = inp.index.get(ref) or {}
        if want != have:
            hand: list[tuple[str, Any, Any]] = []
            if entry.get("hash") and entry["hash"] != V.system_hash(ref.type, cur.attributes, cur.memberships):
                for k in sorted(set(want) | set(have)):
                    if have.get(k) != want.get(k):
                        hand.append((k, cur.attributes.get(k), dz.attributes.get(k)))
                        stats.hand_edits.append((ref, k, cur.attributes.get(k), dz.attributes.get(k)))
            ops.append(SetSystemAttributes(ref, V.system_attributes(ref.type, dz.attributes), tuple(hand)))
            if ref.type == "song" and sorted(cur.attributes.get("tag") or []) != dz.tags:
                stats.tag_changes.append((ref, sorted(cur.attributes.get("tag") or []), list(dz.tags)))
        if dz.memberships != cur.memberships:
            ops.append(SetMemberships(ref, dz.memberships))
        if ref.type == "song":
            if dz.details is not None and entry.get("details_hash") != _details_hash(dz.details):
                ops.append(SetSystemNote(ref, "Sync details", dz.details))
            if dz.memberships.playable_in:
                adv = sync_advance_to_playable({"status": cur.attributes.get("status")})
                if adv is not None:
                    lib = dz.memberships.playable_in[0].identity
                    ops.append(SetStatus(ref, "playable", "agent", {}, f"row found in library container {lib}"))
                    stats.status_advances.append(ref)
    return ops, desired, stats


def _split_artists(raw: str) -> list[str]:
    """Normalised-name adoption at creation (§6.1): a compound credit becomes one artist note per name."""
    import re
    parts = re.split(r",|&|/|\bx\b|\band\b|\b(?:feat|ft|featuring)\b\.?", raw, flags=re.IGNORECASE)
    out = [p.strip() for p in parts if p.strip() and normalize_artists(p)]
    return out or [raw]


class IndexObserver:
    """Writes the index entry right after each create and after every applied operation (§8)."""

    def __init__(self, index: "Index", desired: dict[Ref, Desired]):
        self.index, self.desired = index, desired

    def _put(self, ref: Ref, note_id: str, children: dict[str, str] | None = None) -> None:
        dz = self.desired[ref]
        entry = self.index.get(ref) or {}
        self.index.put(ref, note_id, V.system_hash(ref.type, dz.attributes, dz.memberships), dz.tags, children if children is not None else entry.get("children", {}))
        if dz.details is not None:
            self.index.set_field(ref, "details_hash", _details_hash(dz.details))
        if ref.type == "song" and "status" in dz.attributes:
            self.index.set_field(ref, "status", dz.attributes["status"])
        self.index.save()

    def created(self, op: Create, note_id: str, children: dict[str, str]) -> None:
        self._put(op.ref, note_id, children)

    def applied(self, result: OpResult) -> None:
        op = result.op
        if isinstance(op, Create) or isinstance(op, SetView) or result.action in ("refused",):
            return
        if result.note_id and op.ref in self.desired and op.ref != LIBRARY_REF:
            if isinstance(op, SetStatus):
                self.index.set_field(op.ref, "status", op.status)
                self.index.save()
            elif isinstance(op, (SetSystemAttributes, SetMemberships, SetSystemNote)):
                self._put(op.ref, result.note_id if not isinstance(op, SetSystemNote) else (self.index.note_id_for(op.ref) or result.note_id))
```

Add to `state/index.py`:
```python
    def set_field(self, ref: Ref, name: str, value: Any) -> None:
        self.entries.setdefault(ref.key(), {"note_id": None, "hash": None, "tags": [], "children": {}})[name] = value
```
and make `put` preserve `details_hash` and `status` when the entry already exists (`{**old, "note_id": …, …}`).

- [ ] **Step 6: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_render.py tests/test_build_plan.py tests/test_state.py -v` → PASS.

- [ ] **Step 7: Commit**

```bash
git add src/tinkertune/core src/tinkertune/state/index.py tests/test_render.py tests/test_build_plan.py
git commit -m "feat(core): write-plan builder with hand-edit detection, mapped tags, adoption and the playable exception; renderers; sync report

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 20: `tinkertune sync`

**Files:**
- Create: `src/tinkertune/cli/sync.py`, `src/tinkertune/core/sync.py`
- Modify: `src/tinkertune/cli/__init__.py`
- Test: `tests/test_cli_sync.py`

**Interfaces:**
- Produces: `core/sync.py`: `run_sync(session, pair_ids, dry_run, freeze_scores, out) -> SyncOutcome(report: SyncReport, applied: PlanReport, findings: list[dict], diffs)`; `tinkertune sync [--dry-run] [--freeze-scores] [--skip-validate] [--pair ID]`. Writing command; both locks; the report goes to `reports/<today>-sync.md`; the `Last sync` and `Validation findings` widgets are rewritten through a second, two-operation plan after the main one; validate's flagged identities are written to `state/validate-findings.json` for the next sync's `tinkertune/invalid` tag (validate itself is Task 21; until then `run_sync` calls a stub `validate.run_checks` that returns `[]`).
- Adapter capabilities for scoring come from `load_adapter(provider, role).describe()`; adapters are constructed only for `describe()` here, never fetched.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_sync.py`:
```python
import json
import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]      # provides the autouse adapter stubs (move Task 15's fixture there)


@pytest.fixture
def project(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["fetch"], root)
    assert code == 0, err
    return root


def _backend(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    return b


def test_dry_run_writes_nothing_and_prints_the_plan(project):
    code, out, err = run(["sync", "--dry-run"], project)
    assert code == 0, err
    assert "CREATE   song" in out and "CREATE   album" in out and "[DRY RUN]" in out
    assert _backend(project).list("song") == [] and not (project / "state/index.json").exists()
    assert not (project / "reports").exists()


def test_sync_twice_second_applies_nothing(project):
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    songs = b.list("song")
    assert len(songs) == 18 + len([s for s in songs if s.identity.startswith("mixxx:")]) and len(b.list("album")) >= 1
    assert (project / "state/index.json").exists() and list((project / "reports").glob("*-sync.md"))
    assert (project / "state/pairs/world-bass/diff.json").exists()
    idx = json.loads((project / "state/index.json").read_text())
    assert all(e["hash"] and e["children"].get("Links") for k, e in idx["entries"].items() if k.startswith("song:"))
    code, out, err = run(["sync"], project)
    assert code == 0 and "created: 0" in out and "updated: 0" in out, out
    report = sorted((project / "reports").glob("*-sync.md"))[-1].read_text()
    assert "## Operations" not in report.split("---")[-1]


def test_interrupted_sync_resumes_without_duplicates(project, monkeypatch):
    from tinkertune.backends import fake as fakemod
    orig = fakemod.FakeBackend._run
    calls = {"n": 0}
    def boom(self, plan, known, observer, dry):
        calls["n"] += 1
        if calls["n"] == 1 and not dry:
            partial = orig(self, plan[:7], known, observer, dry)
            raise RuntimeError("killed after seven operations")
        return orig(self, plan, known, observer, dry)
    monkeypatch.setattr(fakemod.FakeBackend, "_run", boom)
    code, out, err = run(["sync"], project)
    assert code == 1 and "killed" in err
    idx = json.loads((project / "state/index.json").read_text())
    assert len(idx["entries"]) == 7, "the index was written after every create, not at the end"
    monkeypatch.setattr(fakemod.FakeBackend, "_run", orig)
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    ids = [s.identity for s in b.list("song")]
    assert len(ids) == len(set(ids)) and len(b.list("album")) == len({a.identity for a in b.list("album")})
    code, out, _ = run(["sync"], project)
    assert "created: 0" in out


def test_hand_edit_is_reported_then_overwritten(project):
    run(["sync"], project)
    b = _backend(project)
    song = next(s for s in b.list("song") if s.attributes.get("score") is not None)
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "score"] + [("score", "1", False)]
    b._save()
    code, out, err = run(["sync"], project)
    assert code == 0 and "hand edit: score 1 →" in out
    assert _backend(project).find("song", song.identity).attributes["score"] == song.attributes["score"]
    assert "Overwritten owner edits" in sorted((project / "reports").glob("*-sync.md"))[-1].read_text()


def test_values_round_trip_canonically(project):
    from tinkertune.core import values as V
    run(["sync"], project)
    for t in V.CONTENT_TYPES:
        for r in _backend(project).list(t):
            for name, value in r.attributes.items():
                d = V.attr_def(t, name)
                raw = V.canonical(d, value)
                assert V.canonical(d, V.parse(d, raw)) == raw, (t, name, value)


def test_mapping_container_songs_are_wanted_tagged_and_queued(project):
    b = _backend(project)
    from tinkertune.core.plan import Create
    from tinkertune.core.records import Memberships, Ref
    white = Ref("source_container", "spotify:white")
    b.apply([Create(white, "White", "<p/>", {"identity": white.identity, "provider": "spotify", "providerRole": "source", "containerNoun": "playlist",
                                             "containerId": "white", "containerName": "White"}, Memberships())], {}, None)
    b.create_config("tag_mapping", "white", {"tagValue": "color/white", "enabled": True}, {"container": b.find("source_container", white.identity).note_id})
    run(["fetch"], project)
    code, out, err = run(["sync"], project)
    assert code == 0, err
    b = _backend(project)
    only = b.find("song", "isrc:ZZWHITE00001")
    assert only is not None and only.memberships.wanted_in == (white,) and only.attributes["tag"] == ["color/white"] and only.attributes["status"] == "missing"
    assert b.parents_of(only.note_id) >= {b.open().roles["songs"], b.find("source_container", white.identity).note_id}
    shared = [s for s in b.list("song") if len(s.memberships.wanted_in) == 2]
    assert len(shared) == 2 and all(len(b.parents_of(s.note_id)) >= 3 for s in shared), "one note, several clones"
    b.notes[only.note_id].labels.append(("ownerTag", "mine", False)); b._save()
    for m in b.list("tag_mapping"):
        b.notes[m.note_id].labels = [l for l in b.notes[m.note_id].labels if l[0] != "enabled"] + [("enabled", "false", False)]
    b._save()
    code, out, err = run(["sync"], project)
    assert code == 0 and "Mapped tags" in sorted((project / "reports").glob("*-sync.md"))[-1].read_text()
    after = _backend(project).find("song", only.identity)
    assert "tag" not in after.attributes and after.attributes["ownerTag"] == ["mine"]
    assert after.memberships.wanted_in == (), "a disabled mapping's container is no longer wanted"


def test_without_multi_parent_relations_only_and_no_exit_7(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.MULTI_PARENT})
    run(["fetch"], root)
    code, out, err = run(["sync"], root)
    assert code == 0, err
    b = _backend(root)
    s = next(s for s in b.list("song") if s.memberships.album)
    assert b.parents_of(s.note_id) == {b.open().roles["songs"]} and s.memberships.album is not None


def test_freeze_scores_and_playable_exception(project):
    run(["sync"], project)
    b = _backend(project)
    song = next(s for s in b.list("song") if s.attributes["status"] == "playable" and s.identity.startswith("isrc:"))
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "acquired", False)]; b._save()
    code, out, err = run(["sync", "--freeze-scores"], project)
    assert code == 0 and "→ playable" in out
    assert _backend(project).find("song", song.identity).attributes["status"] == "playable"
    assert json.loads((project / "state/pairs/world-bass/diff.json").read_text())["_meta"]["frozen_scores"] is True


def test_sync_needs_snapshots(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["sync"], root)
    assert code == 2 and "tinkertune fetch" in err


def test_lock_refuses_a_second_writer(project):
    _backend(project).lock("desktop:9", 3600)
    code, out, err = run(["sync"], project)
    assert code == 5 and "desktop:9" in err
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_cli_sync.py -v` → FAIL (no `sync` command).

- [ ] **Step 3: Implement `core/sync.py`**

```python
"""The sync pipeline (§9.4): read current records in bulk → diff per pair → build the write plan → describe or apply
→ report → validate → rewrite the dashboard text widgets."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from tinkertune.config.records import PairConfig, resolve_pair, wanted_containers
from tinkertune.core import diff as D
from tinkertune.core import validate as VAL
from tinkertune.core.bindings import BindingSet
from tinkertune.core.plan import IndexObserver, PlanInputs, PlanReport, SetSystemNote, build_plan, describe_line, summary
from tinkertune.core.records import LIBRARY_REF
from tinkertune.core.render import last_sync_html, validation_html
from tinkertune.core.report import SyncReport
from tinkertune.core.values import CONTENT_TYPES
from tinkertune.providers.interface import load_adapter
from tinkertune.providers.snapshot import utcnow_iso


@dataclass
class SyncOutcome:
    report: SyncReport
    applied: PlanReport
    findings: list[dict[str, Any]] = field(default_factory=list)
    diffs: list[dict[str, Any]] = field(default_factory=list)


def owner_state(records: list) -> dict[str, dict[str, Any]]:
    return {r.identity: {"exclude": r.attributes.get("exclude") is True, "status": r.attributes.get("status")} for r in records}


def compute_diffs(session, pairs: list[PairConfig], freeze_scores: bool, current_songs: list) -> list[dict[str, Any]]:
    diffs = []
    containers = session.backend.list("source_container")
    for pair in pairs:
        wanted = [D.load_container(session.paths, w.ref, "source", w.tag_values, w.is_pair_source) for w in wanted_containers(session.config, pair, containers)]
        library = D.load_container(session.paths, pair.library, "library")
        signals, hashes = D.load_signals(session.paths, pair.source.provider.name)
        src_caps = load_adapter(pair.source.provider, "source").describe()
        lib_caps = load_adapter(pair.library.provider, "library").describe()
        previous = D.read_diff(session.paths, pair.pair_id) if freeze_scores else None
        diffs.append(D.compute_pair_diff(pair.pair_id, wanted, library, signals, hashes, src_caps, lib_caps,
                                         BindingSet.from_config(session.config.bindings), owner_state(current_songs), previous, date.today()))
    return diffs


def run_sync(session, pair_ids: list[str] | None, dry_run: bool, freeze_scores: bool, out: Callable[[str], None], skip_validate: bool = False) -> SyncOutcome:
    pairs = [resolve_pair(session.config, p) for p in pair_ids] if pair_ids else session.config.enabled_pairs()
    if not pairs:
        resolve_pair(session.config, None)            # raises the usage error with the hint
    current = {t: session.backend.list(t) for t in CONTENT_TYPES}
    diffs = compute_diffs(session, pairs, freeze_scores, current["song"])
    links = {s.identity: session.backend.read_links(s).links for s in current["song"] if s.system_children.get("Links")}
    flagged = VAL.load_flagged(session.paths)
    today = date.today().isoformat()
    ops, desired, stats = build_plan(PlanInputs(diffs, current, session.index, session.config, today, utcnow_iso(), flagged, links))
    if dry_run:
        applied = session.backend.describe(ops)
        for r in applied:
            out(describe_line(r))
    else:
        for d in diffs:
            D.write_diff(session.paths, d["_meta"]["pair"], d)
        applied = session.backend.apply(ops, session.index.known_ids(), IndexObserver(session.index, desired))
        session.index.save()
    findings = [] if skip_validate else VAL.run_checks(VAL.context_from_session(session))
    report = SyncReport(dry_run).from_plan(applied, stats, diffs, [f.as_dict() for f in findings])
    if not dry_run:
        VAL.write_findings(session.paths, findings)
        path = report.write(session.paths.reports_dir, today)
        widgets = [SetSystemNote(LIBRARY_REF, "Last sync", last_sync_html(report)),
                   SetSystemNote(LIBRARY_REF, "Validation findings", validation_html([f.as_dict() for f in findings]))]
        session.backend.apply(widgets, {}, None)
        out(f"report: {path.relative_to(session.paths.root)}")
    counts = summary(applied)
    out(f"created: {counts['created']}  updated: {counts['updated']}  unchanged: {counts['unchanged']}  refused: {counts['refused']}"
        f"  validate findings: {len(findings)}" + ("   [DRY RUN]" if dry_run else ""))
    for section in ("Overwritten owner edits", "Status advanced by sync", "Mapped tags", "Near misses (human adjudication)", "Title drift"):
        for line in report.sections.get(section, []):
            out(f"  {section}: {line}")
    return SyncOutcome(report, applied, findings, diffs)
```

Until Task 21 lands, create `src/tinkertune/core/validate.py` with the four functions `run_sync` needs as stubs: `load_flagged(paths) -> set[str]` (reads `state/validate-findings.json` if present), `context_from_session(session)`, `run_checks(ctx) -> []`, `write_findings(paths, findings)`. Task 21 replaces the bodies.

`src/tinkertune/cli/sync.py`:
```python
from __future__ import annotations

import typer

from tinkertune.cli._context import open_session
from tinkertune.core.sync import run_sync


def sync(ctx: typer.Context,
         dry_run: bool = typer.Option(False, "--dry-run", help="print the exact write plan; write nothing"),
         freeze_scores: bool = typer.Option(False, "--freeze-scores", help="reuse the previous diff's scores (SCORING.md)"),
         skip_validate: bool = typer.Option(False, "--skip-validate")) -> None:
    """Diff every wanted container against its pair's library, build the write plan, apply only what differs, report, validate."""
    s = open_session(ctx, writing=True)
    with s.locked():
        run_sync(s, [ctx.obj.pair] if ctx.obj.pair else None, dry_run, freeze_scores, typer.echo, skip_validate=skip_validate)
```

Register `sync` in `cli/__init__.py`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_cli_sync.py -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/sync.py src/tinkertune/core/validate.py src/tinkertune/cli tests/test_cli_sync.py tests/fixtures/providers.py
git commit -m "feat(cli): sync — diff, write plan, per-create index, report and dashboard widgets

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 21: `tinkertune validate`

**Files:**
- Modify: `src/tinkertune/core/validate.py` (replace the stubs), `src/tinkertune/backends/interface.py` (add `tool_note_labels()` and `parents_of()` as non-abstract methods), `src/tinkertune/backends/fake.py`, `src/tinkertune/backends/trilium/backend.py` (implement both)
- Create: `src/tinkertune/cli/validate.py`
- Test: `tests/test_validate.py`

**Interfaces:**
- Produces: `Finding(ref: str, check: str, message: str)` with `as_dict()`; `ValidateContext(records, config, capabilities, version, recorded_version, roles_labels, links_reader, parents_reader, index)`; `context_from_session(session)`; `run_checks(ctx) -> list[Finding]`; `write_findings(paths, findings)` writing `state/validate-findings.json` `{"generated_at", "flagged": [song identities], "findings": [...]}`; `load_flagged(paths) -> set[str]`; `tinkertune validate [--json]` exiting 4 on findings.
- `StorageBackend.tool_note_labels() -> dict[str, dict[str, str]]` (role → owned labels) and `parents_of(note_id) -> set[str]`; the Fake and Trilium backends implement both (Trilium: `tool_note_labels` from one `#tinkertuneRole` search; `parents_of` from `GET /notes/{id}`).
- Checks (§9.5), each with its `check` name:
  `required-attribute` (per type: song `identity,title,direction,status`; album `identity,albumName`; artist `identity,artistName`; containers `identity,provider,providerRole,containerNoun,containerId,containerName`), `enum-value` (`status`, `direction`, `tier`, `providerRole`), `state-invariant` (`unavailable` needs `statusNote` and `recheckAfter`; `sourced` needs a candidate link; `exclude` needs `excludeReason`; a row in the library with status not `playable`/`unavailable`), `link-malformed` (each link through `validate_link`), `links-unparseable`, `duplicate-isrc`, `container-noun-key` (a container note without `providerRole` in `source|library`), `no-template`, `inheritable-label`, `view-label-missing` (tool-owned notes vs `schema.COLLECTION_ROLES` labels — the Fake has its own expected table: `songs/albums/artists → viewType=table`, `pipeline → viewType=board, board:groupBy=status, searchString`), `illegal-status-edit` (index `status` → current `status` is not an owner edge), `version-drift` (running vs recorded), `tag-mapping-no-pair`, `pair-role` (provider lacks the role), `config-problem` (every `config.problems` line), and when `features.enabled("tree.clones", caps)`: `clone-without-relation` / `relation-without-clone` (song parents versus memberships targets).

- [ ] **Step 1: Write the failing tests**

`tests/test_validate.py`:
```python
import json
import pytest
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def _b(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open(); return b


def _checks(root):
    code, out, err = run(["validate", "--json"], root)
    return code, [f["check"] for f in json.loads(out)["findings"]], out


def test_clean_library_has_no_findings(synced):
    code, checks, out = _checks(synced)
    assert code == 0 and checks == []


def test_owner_breakage_is_reported_never_repaired(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    n = b.notes[song.note_id]
    n.labels = [l for l in n.labels if l[0] != "status"] + [("status", "purchased", False)]
    n.labels.append(("exclude", "true", False))
    other = next(s for s in b.list("song") if s.attributes["status"] == "playable")
    b.notes[other.note_id].labels = [l for l in b.notes[other.note_id].labels if l[0] != "status"] + [("status", "unavailable", False)]
    b._save()
    code, checks, out = _checks(synced)
    assert code == 4 and "enum-value" in checks and "state-invariant" in checks
    assert "illegal-status-edit" in checks, "playable → unavailable without statusNote is also an illegal edit"
    b2 = _b(synced)
    assert b2.find("song", song.identity).attributes["status"] == "purchased", "validate never writes"


def test_links_rules(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.system_children["Links"]].content = json.dumps({"links": [{"url": "https://x.example/a.mp3", "link_kind": "page", "status": "candidate",
                                                                            "trust": 9, "quality": 5, "formats": [], "price": "", "release_scope": "track",
                                                                            "source_type": "other", "found_at": "2026-10-09"}]})
    other = next(s for s in b.list("song") if s.attributes["status"] == "missing" and s.identity != song.identity)
    b.notes[other.system_children["Links"]].content = "{nope"
    b._save()
    code, checks, _ = _checks(synced)
    assert code == 4 and "link-malformed" in checks and "links-unparseable" in checks


def test_structure_checks(synced):
    b = _b(synced)
    song = b.list("song")[0]
    n = b.notes[song.note_id]
    n.relations = [r for r in n.relations if r[0] != "template"]
    n.labels.append(("myLabel", "x", True))
    dup = b.list("song")[1]
    b.notes[dup.note_id].labels = [l for l in b.notes[dup.note_id].labels if l[0] != "isrc"] + [("isrc", song.attributes.get("isrc") or "ZZ", False)]
    b.notes[song.note_id].labels = [l for l in b.notes[song.note_id].labels if l[0] != "isrc"] + [("isrc", song.attributes.get("isrc") or "ZZ", False)]
    songs_note = b.notes[b.open().roles["songs"]]
    songs_note.labels = [l for l in songs_note.labels if l[0] != "viewType"]
    b._save()
    code, checks, _ = _checks(synced)
    assert {"no-template", "inheritable-label", "duplicate-isrc", "view-label-missing"} <= set(checks)


def test_clone_versus_relation(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.memberships.album)
    album_id = b.find("album", song.memberships.album.identity).note_id
    b.notes[song.note_id].parents.remove(album_id)
    b._save()
    code, checks, _ = _checks(synced)
    assert "relation-without-clone" in checks


def test_without_multi_parent_no_clone_checks(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.MULTI_PARENT})
    run(["fetch"], root); run(["sync"], root)
    code, checks, _ = _checks(root)
    assert code == 0 and checks == []


def test_config_findings(synced):
    b = _b(synced)
    sp = next(p for p in b.list("provider") if p.attributes["providerName"] == "spotify")
    b.create_config("pair", "wrong", {"pairId": "wrong", "enabled": False, "sourceNoun": "playlist", "sourceContainerId": "x", "libraryNoun": "crate",
                                      "libraryContainerId": "1"}, {"sourceProvider": sp.note_id, "libraryProvider": sp.note_id})
    b.create_config("tag_mapping", "orphan", {"tagValue": "x", "enabled": True}, {})
    code, checks, _ = _checks(synced)
    assert "pair-role" in checks and "config-problem" in checks


def test_version_drift(synced):
    (synced / "TINKERTUNE.md").write_text((synced / "TINKERTUNE.md").read_text().replace("---\n", "---\ntrilium_version: fake-0\n", 1))
    code, checks, _ = _checks(synced)
    assert "version-drift" in checks


def test_flagged_songs_get_the_invalid_tag_on_the_next_sync(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.note_id].labels.append(("exclude", "true", False)); b._save()
    assert run(["validate"], synced)[0] == 4
    run(["sync"], synced)
    assert "tinkertune/invalid" in _b(synced).find("song", song.identity).attributes["tag"]
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest tests/test_validate.py -v` → FAIL (stubs return nothing; no `validate` command).

- [ ] **Step 3: Implement `core/validate.py`**

```python
"""Schema and state enforcement over the library (§9.5). Reports; never writes."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from tinkertune.core import features as F
from tinkertune.core.features import Capability
from tinkertune.core.links import validate_link
from tinkertune.core.records import Record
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
               "pipeline": {"viewType": "board", "board:groupBy": "status", "searchString": None}}


@dataclass
class Finding:
    ref: str
    check: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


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


def context_from_session(session) -> ValidateContext:
    records = {t: session.backend.list(t) for t in CONTENT_TYPES}
    idx_status = {k.split(":", 1)[1]: e.get("status") for k, e in (session.index.entries.items() if session.index else []) if k.startswith("song:") and e.get("status")}
    return ValidateContext(records=records, config=session.config, capabilities=session.library.capabilities, version=session.library.version,
                           recorded_version=session.marker.trilium_version if session.marker else None,
                           roles_labels=session.backend.tool_note_labels(), links_reader=session.backend.read_links,
                           parents_reader=session.backend.parents_of,
                           note_ids={f"{t}:{r.identity}": r.note_id for t in records for r in records[t]}, index_status=idx_status,
                           roles=session.library.roles)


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
    for role, want in VIEW_LABELS.items():
        have = ctx.roles_labels.get(role)
        if have is None:
            continue
        for name, value in want.items():
            if name not in have or (value is not None and have[name] != value):
                add(f"view {role}", "view-label-missing", f"tool-owned view lost label #{name}" + (f"={value}" if value else "") + "; run `tinkertune setup --refresh-views`")
    if ctx.recorded_version and ctx.version and ctx.recorded_version != ctx.version:
        add("TINKERTUNE.md", "version-drift", f"running backend version {ctx.version} differs from the recorded {ctx.recorded_version}")
    for p in ctx.config.problems:
        add("configuration", "config-problem", p)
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
    out.sort(key=lambda f: (f.ref, f.check, f.message))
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
    flagged = sorted({f.ref.split(" ", 1)[1] for f in findings if f.ref.startswith("song ")})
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
```

`src/tinkertune/cli/validate.py`:
```python
from __future__ import annotations

import json

import typer

from tinkertune.cli._context import open_session
from tinkertune.core import validate as VAL
from tinkertune.errors import ValidationFindings


def validate(ctx: typer.Context, json_out: bool = typer.Option(False, "--json")) -> None:
    """Check every note, view and configuration for schema and state violations. Reports; never repairs. Exit 4 on findings."""
    s = open_session(ctx, writing=False)
    findings = VAL.run_checks(VAL.context_from_session(s))
    if s.paths:
        VAL.write_findings(s.paths, findings)
    if json_out:
        typer.echo(json.dumps({"findings": [f.as_dict() for f in findings]}, indent=2))
    else:
        for f in findings:
            typer.echo(f"{f.ref}: [{f.check}] {f.message}")
        typer.echo(f"{len(findings)} finding(s)")
    if findings:
        raise ValidationFindings(f"{len(findings)} finding(s)") if not json_out else typer.Exit(4)
```

Backend additions: `StorageBackend.tool_note_labels(self) -> dict[str, dict[str, str]]: return {}` and `parents_of(self, note_id) -> set[str]: raise NotImplementedError` on the base; Fake: `tool_note_labels` → `{role: {name: value for name, value, _ in self.notes[nid].labels} for role, nid in self.roles.items() if not role.startswith("template:")}`; Trilium: one `#tinkertuneRole` search mapped the same way.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest tests/test_validate.py tests/test_cli_sync.py tests/conformance -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune tests/test_validate.py
git commit -m "feat(cli): validate — every TuneTracker check translated to attributes plus the Trilium-era checks

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 22: `tinkertune status`

**Files:**
- Create: `src/tinkertune/core/status.py`, `src/tinkertune/cli/status.py`
- Test: `tests/test_cli_status.py`

**Interfaces:**
- Produces: `core/status.py`: `burn_down(songs: list[Record]) -> dict[tier, dict[status, int]]`, `per_container(songs, containers) -> list[dict]` (`identity, name, role, wanted, playable, gap, by_status`), `next_up(songs, limit) -> list[Record]`, `bundles(albums, songs) -> list[dict]` (albums with `queuedTracks ≥ 2`, with their queued songs), `status_doc(session, diffs, top, with_bundles) -> dict`; `tinkertune status [--bundles] [--top N] [--json]`. Read-only; no lock.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_status.py`:
```python
import json
import pytest
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def test_status_json(synced):
    code, out, err = run(["status", "--bundles", "--json"], synced)
    assert code == 0, err
    d = json.loads(out)
    assert set(d["by_tier"]) == {"A", "B", "C", "D"} and sum(d["by_state"].values()) == d["wanted_total"]
    assert d["per_container"][0]["identity"] == "spotify:3QxQjPKOLDbjtJRUEe7VLi" and d["per_container"][0]["gap"] == d["by_state"].get("missing", 0)
    assert d["next"] and d["next"][0]["tier"] <= d["next"][-1]["tier"]
    assert isinstance(d["bundles"], list) and d["dashboard"]


def test_status_text_points_at_the_dashboard(synced):
    code, out, err = run(["status"], synced)
    assert code == 0 and "queue by tier" in out and "dashboard:" in out and "per container" in out
    assert "bundle" not in out
    code, out, _ = run(["status", "--bundles"], synced)
    assert "bundle opportunities" in out


def test_status_before_sync(tmp_path):
    root = fake_project(tmp_path)
    code, out, err = run(["status"], root)
    assert code == 0 and "no songs yet" in out
```

- [ ] **Step 2: Run the tests to verify they fail** → FAIL (no command).

- [ ] **Step 3: Implement**

`src/tinkertune/core/status.py`:
```python
"""The burn-down (§9.5): from the records, never from a snapshot."""
from __future__ import annotations

from collections import Counter
from typing import Any

from tinkertune.core.records import Record
from tinkertune.core.score import order_key
from tinkertune.core.state_machine import STATES

TIERS = ("A", "B", "C", "D")


def wanted(songs: list[Record]) -> list[Record]:
    return [s for s in songs if s.memberships.wanted_in and s.attributes.get("exclude") is not True]


def burn_down(songs: list[Record]) -> dict[str, dict[str, int]]:
    out = {t: {s: 0 for s in STATES} for t in TIERS}
    for s in wanted(songs):
        t, st = s.attributes.get("tier") or "D", s.attributes.get("status") or "missing"
        if t in out and st in out[t]:
            out[t][st] += 1
    return out


def per_container(songs: list[Record], containers: list[Record]) -> list[dict[str, Any]]:
    out = []
    for c in sorted(containers, key=lambda c: (c.attributes.get("providerRole") != "source", c.identity)):
        in_it = [s for s in wanted(songs) if any(r.identity == c.identity for r in s.memberships.wanted_in)] if c.attributes.get("providerRole") == "source" \
            else [s for s in songs if any(r.identity == c.identity for r in s.memberships.playable_in)]
        playable = sum(1 for s in in_it if s.memberships.playable_in)
        out.append({"identity": c.identity, "name": c.attributes.get("containerName"), "role": c.attributes.get("providerRole"),
                    "wanted": len(in_it), "playable": playable, "gap": len(in_it) - playable,
                    "by_status": dict(Counter(s.attributes.get("status") or "missing" for s in in_it))})
    return out


def next_up(songs: list[Record], limit: int) -> list[Record]:
    q = [s for s in wanted(songs) if s.attributes.get("status") == "missing" and s.attributes.get("score") is not None]
    q.sort(key=lambda s: order_key(int(s.attributes["score"]), s.attributes.get("tier") or "D", s.attributes.get("isrc"), s.identity))
    return q[:limit]


def bundles(albums: list[Record], songs: list[Record]) -> list[dict[str, Any]]:
    by_album: dict[str, list[Record]] = {}
    for s in wanted(songs):
        if s.memberships.album and s.attributes.get("status") in ("missing", "sourced"):
            by_album.setdefault(s.memberships.album.identity, []).append(s)
    out = []
    for a in albums:
        queued = by_album.get(a.identity, [])
        if len(queued) < 2:
            continue
        out.append({"identity": a.identity, "album": a.attributes.get("albumName"), "title": a.title, "queued": len(queued),
                    "total_tracks": a.attributes.get("totalTracks"), "release_date": a.attributes.get("releaseDate"),
                    "tracks": [{"title": s.attributes.get("title"), "tier": s.attributes.get("tier"), "score": s.attributes.get("score"), "status": s.attributes.get("status")}
                               for s in sorted(queued, key=lambda s: -(s.attributes.get("score") or 0))]})
    out.sort(key=lambda g: (-g["queued"], -max(t["score"] or 0 for t in g["tracks"]), g["album"] or ""))
    return out


def status_doc(session, top: int, with_bundles: bool) -> dict[str, Any]:
    songs = session.backend.list("song")
    containers = session.backend.list("source_container") + session.backend.list("library_container")
    albums = session.backend.list("album")
    w = wanted(songs)
    bd = burn_down(songs)
    return {"library": {"id": session.library.library_id, "title": session.library.title}, "dashboard": f"#root/{session.library.library_id}",
            "songs_total": len(songs), "wanted_total": len(w),
            "by_state": dict(Counter(s.attributes.get("status") or "missing" for s in w)),
            "by_tier": {t: sum(bd[t].values()) for t in TIERS}, "burn_down": bd,
            "per_container": per_container(songs, containers),
            "next": [{"identity": s.identity, "title": s.title, "tier": s.attributes.get("tier"), "score": s.attributes.get("score"),
                      "artists": s.attributes.get("artistNames") or [], "status": s.attributes.get("status")} for s in next_up(songs, top)],
            "bundles": bundles(albums, songs)[:top] if with_bundles else None}
```

`src/tinkertune/cli/status.py` prints, in this order: library and dashboard pointer; `no songs yet — run tinkertune fetch then sync` when `songs_total == 0`; `queue by state`, `queue by tier`; `per container` lines `name (role): wanted N · playable N · gap N`; `next up (top N)`; with `--bundles`, `bundle opportunities` as TuneTracker's `status.py` printed them (`N tracks ← album (total, date)` then up to eight tracks). `--json` prints `status_doc` as JSON. Register the command.

- [ ] **Step 4: Run the tests** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/status.py src/tinkertune/cli tests/test_cli_status.py
git commit -m "feat(cli): status burn-down with per-container gap and bundles

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 23: `queue`, `link add|reject`, `transition`

**Files:**
- Create: `src/tinkertune/core/queue.py`, `src/tinkertune/cli/queue.py`, `src/tinkertune/cli/link.py`, `src/tinkertune/cli/transition.py`, `src/tinkertune/cli/_notes.py`
- Test: `tests/test_cli_research.py`

**Interfaces:**
- Produces: `core/queue.py`: `candidates(songs, pair_id, today, tier) -> list[Record]` (status `missing`, not excluded, `recheckAfter` ≤ today or absent, score present, pair membership when a pair is named, order tier → score → ISRC); `cli/_notes.py`: `resolve_song(session, note) -> Record` accepting a note id, `isrc:X`, a bare ISRC, or `<provider>:<id>` (exit 3 when nothing matches); `tinkertune queue [--limit N] [--tier A] [--json] [--holder NAME] [--release] [--all] [--show]`; `tinkertune link add NOTE --url … --trust … --quality … --release-scope … --source-type … [--formats a,b] [--price …] [--release-title …] [--covers-isrcs …] [--note …] [--found-at …] [--dry-run]`; `tinkertune link reject NOTE --url … --reason … [--actor owner|agent] [--dry-run]`; `tinkertune link list NOTE`; `tinkertune transition NOTE STATUS --actor owner|agent [--status-note …] [--recheck-after YYYY-MM-DD] [--file-verified PATH] [--dry-run]`.
- `queue` takes no backend lock (it reads and leases locally); `link` and `transition` are writing commands (both locks). After a successful `link`/`transition`, the index's `status` field is updated so `validate` does not report the tool's own write as a hand edit.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_research.py`:
```python
import json
import pytest
from tinkertune.backends.fake import FakeBackend
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


@pytest.fixture
def synced(tmp_path):
    root = fake_project(tmp_path)
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    return root


def _b(root):
    b = FakeBackend(path=root / "state" / "fake.json"); b.open(); return b


def test_queue_selects_orders_and_leases(synced):
    code, out, err = run(["queue", "--limit", "3", "--json"], synced, env={"TINKERTUNE_HOLDER": "me"})
    assert code == 0, err
    d = json.loads(out)
    assert len(d["batch"]) == 3 and all(s["status"] == "missing" and "links" in s for s in d["batch"])
    tiers = [s["tier"] for s in d["batch"]]
    assert tiers == sorted(tiers) and d["holder"] == "me"
    code, out, _ = run(["queue", "--limit", "3", "--json"], synced, env={"TINKERTUNE_HOLDER": "other"})
    assert {s["identity"] for s in json.loads(out)["batch"]}.isdisjoint({s["identity"] for s in d["batch"]}), "leased songs go to nobody else"
    code, out, _ = run(["queue", "--show"], synced)
    assert "6 active lease" in out
    code, out, _ = run(["queue", "--release"], synced, env={"TINKERTUNE_HOLDER": "me"})
    assert "released 3" in out


def test_link_add_advances_and_rejects_by_rule(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    args = ["link", "add", song.identity, "--url", "https://apashe.bandcamp.com/album/majesty", "--trust", "5", "--quality", "5",
            "--release-scope", "album", "--source-type", "bandcamp", "--formats", "aiff,mp3", "--price", "$7", "--note", "Official."]
    code, out, err = run([*args, "--dry-run"], synced)
    assert code == 0 and "[dry-run]" in out and _b(synced).find("song", song.identity).attributes["status"] == "missing"
    code, out, err = run(args, synced)
    assert code == 0 and "missing → sourced" in out, err
    after = _b(synced).find("song", song.identity)
    assert after.attributes["status"] == "sourced" and _b(synced).read_links(after).links[0]["status"] == "candidate"
    code, out, _ = run(args, synced)
    assert code == 0 and "already recorded" in out
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/track.mp3", "--trust", "3", "--quality", "4",
                          "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 0 and "rejected" in out and "direct file link" in out
    code, out, err = run(["link", "add", song.identity, "--url", "https://x.example/flac", "--trust", "4", "--quality", "5",
                          "--release-scope", "track", "--source-type", "other", "--formats", "flac"], synced)
    assert "FLAC only" in out
    idx = json.loads((synced / "state/index.json").read_text())
    assert idx["entries"][f"song:{song.identity}"]["status"] == "sourced"
    assert run(["validate"], synced)[0] == 0, "the tool's own status write is not a hand edit"


def test_link_reject_returns_to_missing_and_refuses_unknown(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    run(["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other"], synced)
    code, out, err = run(["link", "reject", song.identity, "--url", "https://nowhere.example/", "--reason", "x"], synced)
    assert code == 8
    code, out, err = run(["link", "reject", song.identity, "--url", "https://a.example/p", "--reason", "scam"], synced)
    assert code == 0 and "sourced → missing" in out
    assert _b(synced).find("song", song.identity).attributes["status"] == "missing"


def test_unparseable_links_note_is_refused_never_overwritten(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    b.notes[song.system_children["Links"]].content = "{nope"; b._save()
    code, out, err = run(["link", "add", song.identity, "--url", "https://a.example/p", "--trust", "4", "--quality", "4", "--release-scope", "track", "--source-type", "other"], synced)
    assert code == 8 and "parse" in err
    assert _b(synced).notes[song.system_children["Links"]].content == "{nope"


def test_every_transition_and_refusal(synced, tmp_path):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes["status"] == "missing")
    sid = song.identity
    assert run(["transition", sid, "sourced", "--actor", "agent"], synced)[0] == 8, "needs a candidate link"
    assert run(["transition", sid, "acquired", "--actor", "agent"], synced)[0] == 8, "owner edge"
    assert run(["transition", sid, "acquired", "--actor", "owner"], synced)[0] == 0
    assert run(["transition", sid, "imported", "--actor", "agent"], synced)[0] == 8, "needs --file-verified"
    f = tmp_path / "x.aiff"; f.write_bytes(b"x")
    assert run(["transition", sid, "imported", "--actor", "agent", "--file-verified", str(f)], synced)[0] == 0
    assert run(["transition", sid, "playable", "--actor", "agent"], synced)[0] == 8, "row not in the library container"
    assert run(["transition", sid, "unavailable", "--actor", "owner"], synced)[0] == 8
    code, out, err = run(["transition", sid, "unavailable", "--actor", "owner", "--status-note", "gone", "--recheck-after", "2027-01-01"], synced)
    assert code == 0 and _b(synced).find("song", sid).attributes["recheckAfter"] == "2027-01-01"
    assert run(["transition", sid, "missing", "--actor", "owner"], synced)[0] == 0, "unavailable → missing on recheck"
    assert run(["transition", "isrc:NOPE", "missing", "--actor", "owner"], synced)[0] == 3
    playable = next(s for s in _b(synced).list("song") if s.memberships.playable_in and s.attributes["status"] == "playable")
    assert run(["transition", playable.identity, "missing", "--actor", "owner"], synced)[0] == 8
    assert run(["validate"], synced)[0] == 0


def test_note_resolution_forms(synced):
    b = _b(synced)
    song = next(s for s in b.list("song") if s.attributes.get("isrc"))
    for form in (song.note_id, song.identity, song.attributes["isrc"]):
        code, out, _ = run(["link", "list", form], synced)
        assert code == 0 and song.identity in out
```

- [ ] **Step 2: Run the tests to verify they fail** → FAIL (no commands).

- [ ] **Step 3: Implement**

`src/tinkertune/core/queue.py`:
```python
"""The research queue (§9.6): the notes are the queue; a song's status is its position."""
from __future__ import annotations

from tinkertune.core.records import Record
from tinkertune.core.score import order_key


def candidates(songs: list[Record], pair_id: str | None, today: str, tier: str | None) -> list[Record]:
    out = []
    for s in songs:
        a = s.attributes
        if a.get("status") != "missing" or a.get("exclude") is True or a.get("score") is None or not s.memberships.wanted_in:
            continue
        if pair_id and pair_id not in (a.get("pair") or []):
            continue
        if a.get("recheckAfter") and str(a["recheckAfter"]) > today:
            continue
        if tier and a.get("tier") != tier:
            continue
        out.append(s)
    out.sort(key=lambda s: order_key(int(s.attributes["score"]), s.attributes.get("tier") or "D", s.attributes.get("isrc"), s.identity))
    return out
```

`src/tinkertune/cli/_notes.py`:
```python
from __future__ import annotations

from tinkertune.core.records import Record
from tinkertune.errors import NoLibraryError


def resolve_song(session, note: str) -> Record:
    """A note id, `isrc:X`, a bare ISRC, or `<provider>:<item id>`."""
    b = session.backend
    if ":" in note:
        r = b.find("song", note)
        if r:
            return r
    r = b.find("song", f"isrc:{note}")
    if r:
        return r
    for s in b.list("song"):
        if s.note_id == note:
            return s
    raise NoLibraryError(f"no song note matches {note!r} (give a note id, isrc:<ISRC>, a bare ISRC, or <provider>:<id>)")
```

`src/tinkertune/cli/queue.py`: opens a read-only session, loads `Leases`, handles `--release` (`release(holder, all)`), `--show` (prints `identity holder since expires` lines and `N active lease(s)`), otherwise selects `candidates(...)` minus identities leased by other holders, takes `--limit` (default 5), leases them, saves, and prints either JSON `{"pair", "holder", "lease_expires_at", "remaining_after_batch", "batch": [{identity, note_id, title, isrc, artists, album, release_date, tier, score, status, links: [...]}]}` (links via `backend.read_links`) or one line per song `A  86  <title>  (N rejected link(s) — do not re-propose)`.

`src/tinkertune/cli/link.py`: a `typer.Typer()` sub-app with `add`, `reject`, `list`. `add` builds the link with `classify({...})` exactly as TuneTracker's `link.py` did (same option names), runs `validate_link` (errors → `RefusedError`), then the plan `[AppendLink(ref, link)]` plus `SetStatus(ref, "sourced", "agent", {}, "link add")` when the link is a candidate and the song is `missing` (guard through `state_machine.transition` with the existing links plus the new one); `--dry-run` prints `[dry-run] …` from `describe`; otherwise `apply` with an observer that records `status` into the index; a `refused` result raises `RefusedError(detail)`. `reject` mirrors it with `RejectLink` and the `sourced → missing` edge when no candidate remains. `list` prints `{"identity", "note_id", "status", "links"}`.

`src/tinkertune/cli/transition.py`: resolves the song, reads links, builds `state = {"status", "statusNote", "recheckAfter", "links"}` with the options applied, computes `in_library = bool(record.memberships.playable_in)`, `file_verified = Path(opt).expanduser().exists()` (a missing path is `UsageError`), calls `state_machine.transition(...)` (an `IllegalTransition` → `RefusedError(str(exc))`), applies `[SetStatus(ref, STATUS, actor, extra, "transition")]`, updates the index `status`, prints `<identity>: <before> → <after> (<actor>)`.

Register `queue`, the `link` sub-app (`app.add_typer(link_app, name="link")`) and `transition`.

- [ ] **Step 4: Run the tests** → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/core/queue.py src/tinkertune/cli tests/test_cli_research.py
git commit -m "feat(cli): research queue with leases, link add/reject with the hard rules, transition with every guard

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 24: `setup`, `index rebuild`, `test`

**Files:**
- Create: `src/tinkertune/cli/setup.py`, `src/tinkertune/cli/index_cmd.py`, `src/tinkertune/cli/test_cmd.py`
- Test: `tests/test_cli_setup.py`

**Interfaces:**
- `tinkertune setup` options (plan decision 5): `--parent NOTEID [--title T]` (create a library note under a parent; Trilium only; needs `--etapi-url` or the default plus a token from `--etapi-token-file`, `$TINKERTUNE_ETAPI_TOKEN` or the default file), `--write-marker NOTEID` (an existing labelled library; verifies the label through `open()`), `--refresh-views`, `--add-provider KEY=VALUE …`, `--add-pair KEY=VALUE …`, `--add-tag-mapping KEY=VALUE …`, `--etapi-url URL`, `--etapi-token-file PATH`. Without any option and no marker/default library: exit 3 with the choices `set up Trilium` / `set up an Obsidian vault`. Setup declares the features `dashboard.widgets` and `views.collections` and checks them against the backend's capabilities **before** creating anything.
- `--add-*` value syntax: `key=value`, comma-separated lists for multi attributes (`roles=source,library`), relations by name: `--add-pair sourceProvider=spotify libraryProvider=mixxx …`, `--add-tag-mapping container=<containerId> pair=<pairId> tagValue=color/white enabled=true` (the container is looked up among Source Container notes by `containerId`; exit 3 if none).
- `tinkertune index rebuild`: walks every content type through `backend.list`, writes entries with hashes computed from what was found (so the next sync reports no hand edits) and `status` from the current attributes.
- `tinkertune test [pytest args]`: runs `pytest` for the package's tests directory in a subprocess and exits with its code.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli_setup.py`:
```python
import json
from tinkertune.backends.fake import FakeBackend
from tinkertune.core.features import Capability
from tests.helpers import fake_project, run

pytest_plugins = ["tests.fixtures.providers"]


def test_setup_without_widgets_exits_7_naming_the_feature(tmp_path):
    root = fake_project(tmp_path, caps=frozenset(Capability) - {Capability.INTERACTIVE_WIDGETS}, providers=False)
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 7 and "dashboard.widgets" in err and "interactive_widgets" in err


def test_refresh_views_reports_touched_roles(tmp_path):
    root = fake_project(tmp_path, providers=False)
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    n = b.notes[b.roles["songs"]]; n.labels = [l for l in n.labels if l[0] != "viewType"]; b._save()
    code, out, err = run(["setup", "--refresh-views"], root)
    assert code == 0 and "songs" in out


def test_add_provider_pair_and_mapping(tmp_path):
    root = fake_project(tmp_path, providers=False)
    code, out, err = run(["setup", "--add-provider", "providerName=spotify", "adapter=spotify", "roles=source", "nouns=playlist", "credentialFile=~/.spot.json"], root)
    assert code == 0, err
    code, out, err = run(["setup", "--add-provider", "providerName=mixxx", "adapter=mixxx", "roles=library", "nouns=crate,playlist,library"], root)
    assert code == 0, err
    code, out, err = run(["setup", "--add-pair", "pairId=world-bass", "enabled=true", "sourceProvider=spotify", "sourceNoun=playlist",
                          "sourceContainerId=3QxQjPKOLDbjtJRUEe7VLi", "libraryProvider=mixxx", "libraryNoun=crate", "libraryContainerId=1"], root)
    assert code == 0, err
    d = json.loads(run(["backend", "--json"], root)[1])
    assert d["backend"] == "fake"
    assert run(["fetch"], root)[0] == 0 and run(["sync"], root)[0] == 0
    code, out, err = run(["setup", "--add-tag-mapping", "container=3QxQjPKOLDbjtJRUEe7VLi", "pair=world-bass", "tagValue=color/white", "enabled=true"], root)
    assert code == 0, err
    code, out, err = run(["setup", "--add-tag-mapping", "container=nope", "tagValue=x"], root)
    assert code == 3


def test_write_marker_and_nothing_found(tmp_path, monkeypatch):
    import tinkertune.backends.registry as reg
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [])
    code, out, err = run(["setup"], tmp_path, env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 3 and "set up Trilium" in err and "Obsidian" in err
    root = fake_project(tmp_path, providers=False)
    (root / "TINKERTUNE.md").unlink()
    lib_id = FakeBackend(path=root / "state" / "fake.json").library_id
    monkeypatch.setattr(reg, "probe_default", lambda url, token: [(lib_id, "Test Library")])
    monkeypatch.setattr(reg, "make_backend", lambda sel: FakeBackend(path=root / "state" / "fake.json"))
    code, out, err = run(["setup", "--write-marker", lib_id, "--etapi-url", "http://127.0.0.1:37840/etapi", "--etapi-token-file", "~/.config/tinkertune/etapi-token"], root,
                         env={"TINKERTUNE_ETAPI_TOKEN": "t"})
    assert code == 0, err
    text = (root / "TINKERTUNE.md").read_text()
    assert f"library: {lib_id}" in text and "etapi_url: http://127.0.0.1:37840/etapi" in text and "trilium_version: fake-1" in text and "backend: trilium" in text


def test_index_rebuild_then_sync_reports_no_hand_edits(tmp_path):
    root = fake_project(tmp_path)
    run(["fetch"], root); run(["sync"], root)
    (root / "state/index.json").unlink()
    code, out, err = run(["index", "rebuild"], root)
    assert code == 0 and "rebuilt" in out
    idx = json.loads((root / "state/index.json").read_text())
    assert all(e["hash"] and e["note_id"] for e in idx["entries"].values())
    code, out, _ = run(["sync"], root)
    assert "hand edit" not in out and "created: 0" in out
```

- [ ] **Step 2: Run the tests to verify they fail** → FAIL.

- [ ] **Step 3: Implement**

`src/tinkertune/cli/setup.py` — flow:
1. Parse `--add-*` lists into dicts (`_kv(items) -> dict[str, str | list[str]]`, splitting on the first `=`, commas into lists for the §6.2 multi attributes `roles`, `nouns`, `libraryItemId`).
2. `--write-marker NOTEID`: build `Selection(step=1, backend="trilium", root=cwd, …)` by hand from `--etapi-url` (default `DEFAULT_ETAPI_URL`) and the token (`--etapi-token-file`, else env, else default file); `backend = make_backend(sel)`; `lib = backend.open()` (verifies `#tinkertuneLibrary`); `write_marker(cwd / "TINKERTUNE.md", Marker("trilium", NOTEID, url, token_file, lib.version))`; print `wrote TINKERTUNE.md for <title> [<id>]`.
3. `--parent NOTEID`: same client construction with `library_id=None`; `F.check(("dashboard.widgets", "views.collections"), TriliumBackend.CAPABILITIES)`; `lib = backend.setup(LibrarySpec(title, parent))`; write the marker; print the roles created and remind that widget layout and table columns are arranged once in the UI (`docs/TRILIUM.md`).
4. Otherwise `s = open_session(ctx, writing=False, allow_none=True)`; if the selection ended at step 4 the session is `None` → `NoLibraryError("no TinkerTune library here or at the default Trilium; choose:", choices=("set up Trilium: tinkertune setup --parent <noteId>", "set up an Obsidian vault (deferred; not available in this cycle)"))`.
5. `--refresh-views`: `F.check(("dashboard.widgets", "views.collections"), s.library.capabilities)`; `touched = s.backend.refresh_views()`; print `refreshed: …`.
6. `--add-provider`: `s.backend.create_config("provider", values["providerName"], values, {})`.
7. `--add-pair`: resolve `sourceProvider`/`libraryProvider` names via `s.config.providers[name].note_id` (`UsageError` if unknown); attributes are the rest; `create_config("pair", pairId, attrs, relations)`.
8. `--add-tag-mapping`: find the Source Container record with `containerId == values["container"]` (`NoLibraryError` if none); resolve `pair` to the pair note id when given; `create_config("tag_mapping", f"{container name} → {tagValue}", {"tagValue", "enabled"}, {"container": …, "pair": …})`.
9. Every path prints what it did; the command never prompts.

`src/tinkertune/cli/index_cmd.py`: a sub-app `index` with `rebuild`: `s = open_session(ctx, writing=True)`; under `s.locked()`, `idx = Index(s.paths.index_path)` fresh; for each content type and record: `idx.put(r.ref, r.note_id, system_hash(r.type, r.attributes, r.memberships), r.attributes.get("tag") or [], r.system_children)`; songs also get `set_field("status", …)`; for songs, `details_hash` is left unset so the next sync rewrites Sync details once; `idx.save()`; print `rebuilt index: N entries`.

`src/tinkertune/cli/test_cmd.py`: `def test(ctx, args: list[str] = typer.Argument(None))`: `subprocess.call([sys.executable, "-m", "pytest", str(Path(__file__).resolve().parents[3] / "tests"), *(args or [])])` → `raise typer.Exit(code)`.

Register `setup`, `index` (sub-app) and `test`.

- [ ] **Step 4: Run the tests** → `.venv/bin/pytest tests/test_cli_setup.py -v` PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tinkertune/cli tests/test_cli_setup.py
git commit -m "feat(cli): setup (library, marker, views, configuration notes), index rebuild and test

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

### Task 25: Skills, plugin manifests, docs, timing and independence tests

**Files:**
- Create: `skills/{setup,fetch,sync,validate,status,research,import}/SKILL.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `docs/PROVIDERS.md`, `docs/FALLBACK.md`, `tests/fixtures/timing/make_timing_fixture.py`, `tests/test_timing.py`, `tests/test_independence.py`
- Modify: `README.md`, `CLAUDE.md`

- [ ] **Step 1: Independence tests (write first; they must pass against the code as it stands)**

`tests/test_independence.py`:
```python
"""§2.4, §2.5, §14: no provider name in core/, no backend name in core/, capability checks only in features.py and validate.py."""
import re
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "src" / "tinkertune" / "core"
PROVIDER_WORDS = re.compile(r"\b(spotify|mixxx|rekordbox)\b", re.IGNORECASE)
BACKEND_WORDS = re.compile(r"\b(trilium|obsidian|etapi|branch|clone)\b", re.IGNORECASE)


def _src(p: Path) -> str:
    text = p.read_text(encoding="utf-8")
    text = re.sub(r'"""[\s\S]*?"""', "", text)          # docstrings may cite the spec's words
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("#"))


def test_no_provider_name_in_core():
    for p in CORE.glob("*.py"):
        assert not PROVIDER_WORDS.search(_src(p)), f"{p.name} names a provider"
        assert "tinkertune.providers.spotify" not in p.read_text() and "tinkertune.providers.mixxx" not in p.read_text()


def test_no_backend_name_in_core():
    for p in CORE.glob("*.py"):
        assert not BACKEND_WORDS.search(_src(p)), f"{p.name} names a backend or a representation detail"
        assert "tinkertune.backends" not in p.read_text(), f"{p.name} imports a backend"


def test_capabilities_only_in_features_and_validate():
    for p in CORE.glob("*.py"):
        if p.name in ("features.py", "validate.py"):
            continue
        assert "Capability" not in _src(p) and "capabilities" not in _src(p), f"{p.name} branches on a capability"
```
Run it; fix any leak it finds (for example a `# noqa` comment naming a provider is fine, code is not). `core/plan.py`'s `_split_artists` and `records.py` must not mention `mixxx`; `report.py` must not say "branch".

- [ ] **Step 2: Timing test and fixture**

`tests/fixtures/timing/make_timing_fixture.py` generates, deterministically (`random.Random(5)`), a 500-record Spotify-shaped playlist snapshot (`timing-playlist.json`, 120 albums, 200 artists, ISRCs `TT…`), a 300-row Mixxx-shaped `mixxxlib` `track-list.json` sharing 150 titles/artists with the playlist, and signal snapshots; committed output under `tests/fixtures/timing/`.

`tests/test_timing.py`:
```python
import time
import pytest
from tinkertune.backends.fake import FakeBackend
from tests.helpers import fake_project, run

pytestmark = pytest.mark.timing


def test_500_songs_through_the_fake_backend(tmp_path, monkeypatch, capsys):
    root = fake_project(tmp_path)
    # point the stub adapters at the timing fixtures (tests/fixtures/providers.py reads TINKERTUNE_TIMING_FIXTURES=1)
    monkeypatch.setenv("TINKERTUNE_TIMING_FIXTURES", "1")
    assert run(["fetch", "--signals"], root)[0] == 0
    t0 = time.perf_counter()
    assert run(["sync"], root)[0] == 0
    first = time.perf_counter() - t0
    b = FakeBackend(path=root / "state" / "fake.json"); b.open()
    ops = b.op_count
    t0 = time.perf_counter()
    assert run(["sync"], root)[0] == 0
    second = time.perf_counter() - t0
    print(f"\ntiming: first sync {first:.2f}s, {ops} fake operations, {len(b.list('song'))} songs; second sync {second:.2f}s")
    assert len(b.list("song")) >= 500 and second < first
```
When the live suite runs, `tests/conformance/test_trilium_live.py` gains `test_live_timing` doing the same through `TriliumBackend` and printing `client.calls` — the number the spec wants measured before anyone optimises.

- [ ] **Step 3: Skills**

Seven `SKILL.md` files. Each starts with frontmatter (`name`, `description`) as TuneTracker's do, then **Where things are** (the command is `tinkertune`, installed from this repository's venv; the project directory holds `TINKERTUNE.md`, `state/`, `reports/`; the library lives in Trilium and is read with the Trilium MCP tools), then **Backend first**: run `tinkertune backend` and handle exit 3 (ask the owner which library, or offer `setup`), 5 (say who holds the lock and when it expires; never `unlock --force` without the owner), 6 (say Trilium is unreachable or too old; stop), 7 (quote the feature and capability; ask whether to set up Trilium or Obsidian; never work around it). Then the procedure:

- `setup`: ask for the parent note (search with the Trilium MCP `search_notes` by title; the owner picks), run `tinkertune setup --parent <id> --title …` (and `--etapi-url` when Trilium is not on `localhost:8080`), relay the dashboard arrangement note from `docs/TRILIUM.md`, then ask for the first provider and pair and create them with `setup --add-provider …` / `--add-pair …`; colour playlists: create the Source Container note from the template in Trilium (the owner does it in the UI, or the skill explains the three attributes), then `--add-tag-mapping`.
- `fetch`, `sync`, `validate`, `status`: TuneTracker's texts with the command names, `--dry-run` first for sync, the report path, and `status` pointing at the dashboard note (`#root/<library id>` from `tinkertune backend --json`). `validate` has no `--fix-safe`: findings on system attributes are fixed by `sync`, findings on owner attributes are described to the owner.
- `research` and `import`: TuneTracker's hard rules and procedures verbatim (pages never files; never re-propose a rejected link; FLAC-only rejected; prefer releases that clear several queued tracks; record price, formats and release scope; never download; never set status by hand; run `tinkertune sync` yourself afterwards), with `tinkertune queue --limit 5 --json`, `tinkertune link add <identity> …`, `tinkertune transition …`; `import` reads `libraryRoot` and `beetsConfig` from the Mixxx provider note (read it with the Trilium MCP `get_note`) and still stops at `imported`.

`.claude-plugin/plugin.json`: `{"name": "tinkertune", "version": "0.1.0", "description": "…", "author": {"name": "Trevor Radcliffe"}}`; `.claude-plugin/marketplace.json` as TuneTracker's with `tinkertune-local` and `claude plugin marketplace add ~/src/tinkertune`.

- [ ] **Step 4: Docs**

`docs/PROVIDERS.md`: TuneTracker's text rewritten for `providers/interface.py` (`AdapterCapabilities`, `Snapshot`, `load_adapter`), the Provider configuration note instead of `providers.yaml`, and the mixxxlib subprocess section (commands used, exit-code relay, `MIXXXLIB_FAKE_DIR` for tests). `docs/FALLBACK.md`: TuneTracker's with `credentialFile` on the provider note and `$TINKERTUNE_SPOTIFY_CREDENTIAL`. `README.md`: what it is (spec §1), install (venv, `pip install -e '.[dev]'`, the ETAPI token at `~/.config/tinkertune/etapi-token`, `mixxxlib` on `PATH`), first run (`setup --parent`, `--add-provider`, `--add-pair`, `fetch`, `sync --dry-run`, `sync`, `status`), the command table with exit codes, the plugin install line, test commands (`.venv/bin/pytest`, `-m timing`, the live suite's three variables), and pointers to `docs/`. `CLAUDE.md`: spec and plan paths, "run `.venv/bin/pytest` before claiming anything works", "zsh for shell scripts", "never write to the Mixxx database".

- [ ] **Step 5: Run everything**

Run: `.venv/bin/pytest -v` → all PASS, `test_trilium_live.py` SKIPPED. Run `.venv/bin/pytest -m timing -s` and record the printed numbers in the README's testing section.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "feat: skills, plugin manifests, docs, timing and independence tests

Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>"
```

---

## Self-review against the spec

**Spec coverage.** §1.1 in-cycle items: command (1, 8, 15, 20–24), interface + Trilium + Fake (4, 9–11), selection and marker (5, 8, 24), data model (2, 3, 19), adapters (12–14), pipeline (16–23), tag mappings at sync (6, 18, 19, 20), views and six widgets (10, 11, 20), skills (25). §2 constraints: each is a global constraint with a test (`never prompts`: no `input()`/`typer.prompt` anywhere — add a one-line grep assertion to `tests/test_independence.py`). §3: Task 5 covers every branch; Task 8/15 the writing-without-marker exit. §4.1–4.4: Tasks 4, 10, 3 (features), 19 (ordering, hand edits, canonical values). §5: Task 10/11 (tree, clones, system children, lock, version). §6: Task 2 (schema), 19 (every attribute written), 6 (configuration types). §7: Tasks 12–14; `fetch --signals` refusal in 15. §8: Task 7 (index after every create via the observer in 19/20; leases; lock), 24 (rebuild). §9: 15, 16–23. §10: the exit table in Task 1, exercised by the CLI tests; `unlock --force` in Task 8; `test` in 24. §11: the Crate Rules template and collection exist (Task 10 schema, Task 6 reads them) — nothing in the first cycle writes them. §12: Task 25. §13: the file structure section mirrors it. §14: every listed test maps to Tasks 4, 5, 13, 14, 20, 21, 23, 24, 25. §15: the decisions section.

**Placeholder scan.** No "TBD/TODO". Task 22's CLI printing and Task 23's `queue`/`link`/`transition` CLI bodies are described by exact option lists, outputs and the core functions they call rather than full code listings; their tests pin the observable behaviour (exit codes, messages, state changes). The three widgets use `preact/hooks` imports and the global `api`; whether Trilium 0.106.0's JSX sandbox resolves that import is the one thing only the live checklist in `docs/TRILIUM.md` can confirm, and the fallback (a plain `<p>` with the same search done without hooks) is a one-file change pushed by `setup --refresh-views`.

**Type consistency.** `Ref`, `Memberships`, `Record` (Task 3) are used unchanged by 4, 6, 10, 18–23. `Create.attributes` carries owner defaults only at creation (4, 19). `OpResult.action` values are the five in Task 4 everywhere. `PlanObserver.created(op, note_id, children)` (4) is what `IndexObserver` (19) implements and both backends call (4, 10). `LinksDoc` (4) is what `read_links` returns in 10, 19, 21, 23. `AdapterCapabilities.signals` names are the five `SIGNALS` strings (12) consumed by `available_signals` (17) and `fetch` (15). `StatePaths` (5) is used by 15, 18, 20, 21, 24. `Index.put/set_field` (7, 19) match 24's rebuild. `Finding.as_dict()` (21) is what `render.validation_html` and `SyncReport.from_plan` (19, 20) consume.
