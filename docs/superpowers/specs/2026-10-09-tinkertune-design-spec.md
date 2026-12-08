# TinkerTune Design Spec

> Copy of the Trilium note **TinkerTune Design Spec** (note id `5THkR7atXYPL`, revision 5, 2026-10-09), taken when this repository was created. The Trilium note is the editable original; links of the form `#root/…` resolve inside Trilium.

**Sources:** the [Design](#root/xFj3HNvX7zpe/dEEBaWC0keZc) subtree (eight topic notes), the Components and Interfaces notes it clones, the [Glossary](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb), and TuneTracker's `docs/DESIGN.md` for everything marked "unchanged". Decisions were taken in the brainstorm of 2026-10-09; revisions 2 to 5 apply the design review of the same day (§16). This spec covers the **first build cycle**: the foundation and the gap pipeline, on Trilium. Classification and crate generation are specified only as far as the schema must anticipate them (§11); the Obsidian backend only as far as the interface must allow it (§4.3).

## 1. Purpose

[TinkerTune](#root/xFj3HNvX7zpe) is DJ library management built on a knowledge-management app: a [Library](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/PtdCYo6cTW7L) of notes about songs, albums, artists and [Container](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/ftnZlnOYLBfU)s, kept in sync with music [Provider](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/WvKhsESp7g20)s by a deterministic command, and worked by Claude skills that exercise judgement only where judgement is needed. It succeeds TuneTracker, whose one backend was Obsidian, with a [Storage Backend](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/NrOi1ZAJskol) abstraction, [Trilium](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/qsEGLUcV5FcD) as the preferred backend, and a data model shaped for rule-driven crate generation.

The first cycle delivers what TuneTracker does today, on the new foundation: diff source containers ([Spotify Playlist](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/SGbJGi3iQq0k)s) against a [Library Container](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/pUtB65Lnr4CV) (a [Mixxx Crate](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/f2CpLZOqhbEP), or the whole Mixxx library), rank the gap by listening signals, research legitimate download pages for the top of the queue, import what the owner buys, and never clobber, churn or re-suggest.

### 1.1 Scope

**In this cycle**

*   The [tinkertune command](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/Rno7CiXe9Lfe): a new Python package and Typer CLI in a new repository.
*   The [Storage Backend Interface](#root/xFj3HNvX7zpe/sWwsCd2ilJCf/M7HryasLd5dL), the [Trilium Storage Backend](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/Yp8JSyRrUQsz) over ETAPI, and the [Fake Storage Backend](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/g9QQXITaFsRI) for tests.
*   Backend selection, the library marker, and the stop-and-ask rule for unsupported features.
*   The data model: five content note types, five configuration note types, [Tag](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/9TOYhgelUxbz)s, templates, ownership zones, memberships rendered as relations and clones.
*   The [Provider Adapter Interface](#root/xFj3HNvX7zpe/sWwsCd2ilJCf/JUuNugEVT398), the [Spotify Provider Adapter](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/BFqIQuY1isKq) (source) and the [Mixxx Provider Adapter](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/NHMWonxYIenK) (library, over mixxxlib).
*   The gap pipeline: fetch, match, rank, sync, state machine, validate, status, queue, links, transitions.
*   [Tag Mapping](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/JKjG7EM5S6GD)s applied at sync, so the colour playlists tag songs, and feed the queue, from day one.
*   Views: collection views and the dashboard with its six first-cycle widgets.
*   Skills: `setup`, `fetch`, `sync`, `validate`, `status`, `research`, `import`, as a Claude Code plugin.

**Designed, built in the second cycle:** [Crate Rule](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/yIAgyqg0wir5) evaluation, `crates plan` / `crates apply`, the Crates widget (see [Classification and Crate Generation](#root/xFj3HNvX7zpe/dEEBaWC0keZc/MVcsxobGyQ2p)). The Crate Rules collection and template exist from the first cycle so the schema is complete.

**Deferred:** the [Obsidian Storage Backend](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/48OjiLoWqkZy); Spotify as a library; [rekordbox](#root/xFj3HNvX7zpe/yvRSsIpnf2Pb/aHiPxHruekpe); adoption of the existing TuneTracker vault (the new library starts empty).

**Never:** downloading audio without the owner's go-ahead (R30: a direct file link is recorded like a page, and fetched only when the owner says yes. R33: that yes may be a standing one the owner wrote in the library's RESEARCH.md; it then covers only a recorded direct file that is free, of trust 4 or higher, whose HEAD check answered 200 with an audio or zip type, and it moves the song to acquired but never reaches import without the owner); writing to Spotify, the music library or beets config; writing to the Mixxx database except through mixxxlib's gated crate commands (second cycle); fuzzy matching; auto-purchase; AI anywhere in classification or crate derivation; exceeding the configured Spotify request rate; recording a candidate page the tool has not checked, unless the agent states what it saw and the link is flagged to the owner (R32); getting around a store's bot blocking — the tool sends one request with a browser User-Agent, and a page that refuses it is `blocked`, never retried, spoofed or solved (R32).

## 2. Standing constraints

1.  **Code writes, agents read.** Every note write goes through the tinkertune command and the Storage Backend Interface. Skills read through MCP servers and record through the command.
2.  **Ownership zones are disjoint and enforced at the interface** (§4.2). System attributes are rewritten each sync; owner attributes and note bodies are written once at creation; links are append-only as a set, and an individual entry's non-identity fields are amendable only through `amend_link`, which records what it changed (revision 9); notes are never deleted; content notes are never renamed, and a configuration note's title is tool-owned — `setup` writes its canonical form and converges it when it drifts (revision 6).
3.  **Deterministic core.** Below a provider snapshot everything is a pure function over files on disk and the backend's current attributes. Same inputs, same write plan.
4.  **Provider-neutral core.** Only adapters know a provider. Container notes are keyed by role (source, library), never by the provider's noun.
5.  **Backend-neutral core.** Only backends know Trilium or Obsidian. Rules, matching and ranking never see a backend, and the core never asks a backend for a representation detail such as a branch.
6.  **Unsupported means stop and ask.** A feature needing a capability the active backend lacks tells the owner and asks whether to set up Trilium or Obsidian. No improvised workaround (§4.4).
7.  **mixxxlib is a black box** called as a subprocess under the [mixxxlib Interface Contract](#root/xFj3HNvX7zpe/sWwsCd2ilJCf/3hLC2RKylgfH). TinkerTune sequences; mixxxlib never orchestrates.
8.  **Dry-run first.** Every writing command has `--dry-run` printing the exact write plan; skills run it before the real thing and report what it said.
9.  **The command never prompts.** It has no TTY. Anything that needs a decision exits with a code and the choices; the skill asks the owner.
10.  **The backend is required.** Every command opens the library first. If Trilium is unreachable the command exits 6 and does nothing; there is no offline mode and no cache.
11.  **Idempotent under interruption.** A sync killed at any point leaves a state the next sync repairs without creating duplicates (§4.2).

## 3. Backend selection and library marker

Per [Backend Selection and Library Marker](#root/xFj3HNvX7zpe/dEEBaWC0keZc/Ucpj7U7r9lbG).

*   **`TINKERTUNE.md`** marks a TinkerTune library. Its home is `$XDG_CONFIG_HOME/tinkertune/` (`~/.config/tinkertune/`); a copy in a project directory is still honoured and keeps its state beside it. Frontmatter: `backend: trilium | obsidian`; for Trilium `library: <noteId>`, `etapi_url`, `etapi_token_file` (a path, never the token), `trilium_version` (recorded at setup); for Obsidian `vault: <path>`. The body is the owner's. `etapi_url` is `http://localhost:8080/etapi` while Trilium runs on this machine and the sync server's URL once it moves to the desktop.
*   **In Trilium** the library note carries `#tinkertuneLibrary` and is never root.
*   **Order, first match wins:** (1) `--trilium` / `--obsidian`, both is an error; (2) `TINKERTUNE.md` in the cwd or nearest ancestor, else at `~/.config/tinkertune/TINKERTUNE.md`; (3) Trilium reachable at `http://localhost:8080/etapi` within two seconds with a token from `$TINKERTUNE_ETAPI_TOKEN` or `~/.config/tinkertune/etapi-token`, then `#tinkertuneLibrary` search; (4) nothing.
*   **Step 3 serves read-only commands and `setup` only.** A writing command (`sync`, `fetch`, `link`, `transition`) without a marker exits 3 with the message "no TINKERTUNE.md here or in ~/.config/tinkertune; run `tinkertune setup --write-marker <noteId>`", so `state/` is never created in a stray directory. With several labelled libraries, step 3 exits 3 listing them and the skill asks which. In case 4 the command exits 3 and the `setup` skill asks whether to set up Trilium or an Obsidian vault.
*   **Capabilities** are declared by the backend and checked per feature before a command does anything (§4.4).
*   `tinkertune backend` prints which backend and library were chosen, by which step, the Trilium version, the backend's capabilities, and whether a lock is held and by whom.

## 4. Storage Backend Interface

Per [Storage Backend Interface](#root/xFj3HNvX7zpe/sWwsCd2ilJCf/M7HryasLd5dL).

### 4.1 Operations

*   `open(selection) → Library` — resolve the marker, check the backend version, read the configuration collections (§6.2), return the backend's identity and its capabilities (§4.4).
*   `list(type) → [Record]` — every note of a type with attributes, memberships and backend id, as backend-neutral records, read in bulk (paged search with attributes). `find(type, identity) → Record | None` — one note by identity label, used before every create. `read_links(record) → [Link]`.
*   `describe(plan) → PlanReport` and `apply(plan) → PlanReport` — the write plan (§4.2); `describe` is what `--dry-run` prints and never touches the backend.
*   `setup(library_spec)` — templates, collections, views, dashboard, marker label (§5.1); `refresh_views()`.
*   `lock(holder, ttl)` / `unlock(force=False)` — the cross-machine lock (§8).

### 4.2 Write plan and ownership

A plan is an ordered list of operations, each naming its zone:

| Operation | Zone | Allowed when |
| --- | --- | --- |
| `create(type, title, body, attributes, memberships)` | creation | `find` returned nothing; the only time a body, a title or an owner attribute is written. The index entry is written immediately after the create returns, before the next operation. |
| `set_system_attributes(note, attributes)` | system | always; a hand edit is detected by hash (below), logged old → new, then overwritten |
| `set_memberships(note, memberships)` | system | always; see **memberships** below |
| `set_system_note(note, title, content)` | system note | any note labelled `#tinkertuneSystem`: a song's Sync details, a dashboard text widget; rewritten whole |
| `append_link(note, link)` / `reject_link(note, url, reason)` / `amend_link(note, url, changes, actor, reason)` | links | append-only for the SET of links: one is never removed, and a rejected link is never un-rejected. `amend_link` (revision 9) is the one operation that rewrites an entry, and only its non-identity fields — never `url`, `link_kind`, `status`, `rejected_reason` or `found_at` — so no status moves without the state machine; the previous value and the stated reason are appended to the entry's own `amendments` list. All three are refused if the Links note does not parse |
| `set_view(spec)` | views | setup and refresh only |

There is no rename, no note delete, no body rewrite, no owner-attribute write after creation.

**Memberships, not parents.** The core never mentions branches, clones or parents. A song's memberships are a backend-neutral record: its album, its artists, the containers it is wanted in, the containers it is playable in. `set_memberships` hands the backend the complete desired set, and the backend decides how to represent it: always as relations (`~album`, `~artist`, `~wantedIn`, `~playableIn`), and, when the backend has `multi_parent`, also as branches under the album, artist and container notes. Inside a backend that renders branches, additions are applied before removals and the canonical home branch is never removed, so a note can never lose its last branch. A backend without `multi_parent` stores relations only and that is the complete representation, not a fallback; `validate` checks branches against relations only where branches exist.

**Hand-edit detection:** the index (§8) stores a hash of the system attributes and memberships last written per note; a mismatch on read means the owner edited a system field, which the report lists before the overwrite. **Canonical values:** every attribute has a declared type (text, number, date, datetime, boolean, relation) and one serialisation per type, applied before both the hash and the write, so a value read back never differs from what was written. **Ordering:** albums, artists and containers are created before the songs whose memberships name them, so a relation always has a target. Every applied operation reports what it did in the same shape as `describe`, so the sync report is derived from the applied plan.

### 4.3 Implementations

*   **Trilium** (§5), over ETAPI with the token from `etapi_token_file`. The ETAPI client is `trilium-py` if it covers attributes, branches and attachments; otherwise a thin client over `requests`. Decided in the plan, not here.
*   **Fake**: in-memory, declares all capabilities, lets tests switch any off; the conformance suite every backend passes.
*   **Obsidian**: deferred. The interface must allow it: files with frontmatter, nested tags, companion file for the system note, Bases for views, relations only.

### 4.4 Capabilities and features

A backend exposes a frozen set of **capabilities**, read once in `open()` and constant for the run:

| Capability | Meaning | Trilium | Obsidian | Fake |
| --- | --- | --- | --- | --- |
| `multi_parent` | a note can sit under several parents, so memberships are also rendered as branches | yes | no | yes, switchable |
| `collection_views` | table and board views rendered from attributes, with board drag editing a label | yes | no | yes, switchable |

The core keeps one table of named **features**, each with the capabilities it requires:

| Feature | Requires | Used by |
| --- | --- | --- |
| `views.collections` | `collection_views` | `setup`, `setup --refresh-views` |
| `pipeline.board` | `collection_views` | `validate` (the board-drag rule, §9.4) |
| `tree.clones` | `multi_parent` | `validate` (branch-versus-relation check) |

A command declares the features it exercises. After `open()` and before any other work, it checks each feature's requirements against the backend's capabilities; the first miss exits 7 with the feature and the capability named, and the skill asks the owner whether to set up Trilium or Obsidian. No feature degrades silently; a feature that is not needed by a command is not checked. Capabilities have two consumers only: this gate, and `validate`, which uses them to know what the backend is expected to contain. Nothing in `core/` branches on a capability for any other reason, and the provider-independence test (§14) has a backend-independence twin that enforces it.

## 5. The Trilium library

Per [Trilium Storage Backend](#root/xFj3HNvX7zpe/CHNzgA9VkH5p/Yp8JSyRrUQsz) and [Views](#root/xFj3HNvX7zpe/dEEBaWC0keZc/CmwqkuAgGPS3).

### 5.1 Tree

```
<Library>                      #tinkertuneLibrary, collection #viewType=dashboard
├── TINKERTUNE                 configuration root
│   ├── Templates              one template note per type (§6)
│   ├── Providers              one note per provider
│   ├── Pairs                  one note per pair
│   ├── Tag Mappings           one note per mapping
│   ├── Crate Rules            one note per rule (evaluated in cycle two)
│   └── Bindings               one note per binding
├── Songs                      collection, Table view, children hidden from the tree; canonical home of every song
├── Pipeline                   saved search over Songs, Table view (status, tier, score, direction, addedAt, tag), ordered tier → score → ISRC
├── Albums                     collection, Table view, children hidden from the tree
├── Artists                    collection, Table view, children hidden from the tree
├── Source Containers          collection; one note per source container
├── Library Containers         collection; one note per library container
├── <widgets>                  dashboard widgets: seven text notes the tool writes (§5.3: six on every sync)
└── Sources                    render note (vanilla jQuery path, revision 8); its archived HTML child `Sources view` is rewritten on every sync; that child's archived frontend-script child `Sources script` is a shipped file
```

Each song note has two children: **Sync details** (`#tinkertuneSystem`, text, rewritten whole each sync) and **Links** (`#tinkertuneSystem`, code note, `application/json`, append-only). The Trilium backend renders a song's memberships as relations **and** as **clones** under its album note, each artist note, and every container note it is wanted in or playable in; the backend owns that clone set, and the canonical Songs branch is never removed. Album, artist and container notes are collections with Table view, children hidden from the tree, so they show their cloned songs as a table without showing them in the tree. **The clones are a deliberate second copy of membership** beside the relations: the backend writes both from the same memberships record, and `validate` checks that they agree.

### 5.2 Attributes

Every instance carries `~template` to its type's template under `TINKERTUNE/Templates`; the template defines the type's promoted attributes with their types (`number` for scores and counts, `date` for dates), so Table views sort correctly. **No label is inheritable.** Titles are set at creation and never changed; title drift against the provider is reported, as in TuneTracker. Mapped tags are the multi-valued label `tag`, system-owned; owner tags are the multi-valued label `ownerTag`, never written by the tool (§6.3). Template definitions are files in the repository (`backends/trilium/templates/<type>.json`, generated from the schema); `setup` copies them in and `setup --refresh-views` re-applies every attribute they declare. (Revision 6.)

### 5.3 Views and dashboard

Setup creates the collections and views above, and the dashboard's seven widgets — **Burn-down**, **Next up**, **Bundles**, **Last sync**, **Validation findings**, **Quick links**, **Crates** — as text notes, every write compared against current content first: `sync` rewrites the six widgets derived from library data (Burn-down, Next up, Bundles, Last sync, Validation findings, Crates); `setup` writes all seven; and `setup --refresh-views` rewrites Quick links, derived from the roles it converges, and fills the three record-derived widgets only when it converts a legacy render note, data freshness after that being `sync`'s job (revision 6: the first three were Preact render notes until Trilium 0.106.0's sandbox proved unable to resolve `preact/hooks`). **What the tool can and cannot configure:** view type, grouping label, hidden-children and search string are labels and are set by the tool; Table column selection, order and widths, and widget layout, are stored as attachments and are the owner's to arrange once in the UI. `setup --refresh-views` recreates the tool-owned notes and labels and touches nothing the owner added. `validate` warns when a tool-owned view has lost a label it needs.

**Revision 8 (2026-10-20).** The seven derived/report widgets remain text notes. An eighth widget, **Sources**, is a `render` note on the vanilla path (an HTML code child the tool writes, and that child's frontend-script child read through `api.$container` and jQuery) — distinct from the JSX/Preact path revision 6 retired, which is not revisited because the sandbox cannot resolve `preact/hooks`. `sync` rewrites the view child on every run through the same compare-before-write path as the text widgets; `setup` and `setup --refresh-views` create and converge all three notes; `validate` warns on a retyped note, a lost `~renderNote`, a mis-nested script or an unparseable data block. The owner-arrangement boundary is unchanged: Table columns and widget layout remain attachments the tool never writes. The full design is `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md`.

### 5.4 Lock and version

`sync`, `fetch`, `link` and `transition` set `#tinkertuneLock=<holder>|<expiry ISO 8601>` on the library note and clear it on exit; expiry is one hour. Another process refuses to run (exit 5) while an unexpired lock exists; `tinkertune unlock --force` clears a stale one and `backend` reports any lock. `setup` records the Trilium version from `/etapi/app-info` in `TINKERTUNE.md`; `open` refuses (exit 6) below the minimum version the backend declares, and `validate` warns when the running version differs from the recorded one. The cross-machine lock matters once Trilium runs as a sync server on the desktop; while it runs only on this machine, the local lock is doing the work.

## 6. Data model

Per [Data Model](#root/xFj3HNvX7zpe/dEEBaWC0keZc/oeMzyxX9Pgp2). Label names are camelCase. Relations are prefixed `~` here. **S** = system-owned, **O** = owner-owned, **C** = set at creation only.

### 6.1 Content types

**Song** (identity: ISRC, else `provider:trackId`)

| Attribute | Zone | Notes |
| --- | --- | --- |
| `isrc` | S | may be empty for library-only songs |
| `title`, `artistNames` (multi), `albumName`, `releaseDate`, `durationMs`, `normKey` | S | from the canonical record |
| `spotifyTrackId` (multi), `spotifyAlbumId`, `spotifyArtistId` (multi), `mixxxTrackId` (multi), `mixxxPath` (multi) | S | provider-scoped ids; a new provider adds its own labels |
| `bpm`, `key` | S | from the Mixxx snapshot when present; inputs for cycle-two rules |
| `direction` | S | `source_only`, `library_only`, `both` |
| `pair` (multi), `addedAt`, `containerPosition` | S | `addedAt` is the earliest across the song's wanted containers |
| memberships: `~album`, `~artist` (multi), `~wantedIn` (multi), `~playableIn` (multi) | S | one record, rendered as relations and, with `multi_parent`, clones; `wantedIn` lists every source container holding the song, including tag-mapping containers; `wantedIn` minus `playableIn` is the gap |
| `score`, `tier`, `scoreBasis`, `scoredAt`, `snapshotHash` | S | §9.3; signal detail goes in Sync details |
| `tag` (multi) | S | mapped tags, §6.3 |
| `ownerTag` (multi) | O | hand-added tags, never written by the tool |
| `status` | O (+ the §9.4 exception) | `missing`, `sourced`, `acquired`, `imported`, `playable`, `unavailable` |
| `statusNote`, `exclude`, `excludeReason`, `recheckAfter`, `ownerRating` | O |  |
| body | O, C | created with the title and a one-line summary; never written again |
| Sync details (child) | S | tier, score, direction, the signal table, the Sources table, match evidence |
| Links (child) | links | §9.6 |

**Album** (identity: provider album id, else normalised name adopted onto an id-based note of the same name): `albumName`, `albumType`, `releaseDate`, `totalTracks`, `knownTracks`, `coverUrl`, `spotifyAlbumId`, `~albumArtist` (multi), `queuedTracks`, `playableTracks` (all S). An album note lists only songs seen in a synced container, never a full tracklist.

**Artist** (identity: provider artist id, else normalised name): `artistName`, `spotifyArtistId`, `libraryCount`, `affinityPoints`, `isTopArtist`, `queuedCount` (all S). Normalised-name adoption (case, punctuation, the `feat.` splitter) runs at creation, so one artist is one note.

**Source container** and **Library container** (identity: `provider` + `containerId`): `provider`, `providerRole` (`source` or `library`), `containerNoun`, `containerId`, `containerName`, `pair` (multi), `~pairedContainer`, `trackCount`, `lastFetched`, `snapshotHash` (S); source adds `distinctIsrcs`, `duplicateReleases`, `episodesSkipped`, `localFiles`, `oldestAdded`, `newestAdded`; library adds `trackRows`, `formats` (multi, `aiff=157`), `missingBpm`, `pathsVerified`, `pathsMissing`, `sourceOnlyCount`, `libraryOnlyCount`, `overlapCount`; body is the owner's (O, C). Anything filtering containers filters on `providerRole`, never on the noun. **The whole library is a container:** a library container with `containerNoun=library` and `containerId=*` is the provider's entire collection (for Mixxx, `track list`), so every Mixxx track has a song note even when it is in no crate. A pair may target it, and cycle two's crate rules depend on it.

### 6.2 Configuration types (owner-edited, under `TINKERTUNE`)

| Type | Attributes |
| --- | --- |
| **Provider** | `providerName`, `adapter` (`spotify`, `mixxx`), `roles` (multi), `nouns` (multi), `credentialFile`, `rateLimitPerMinute` (Spotify: default 30, §7); Mixxx adds `mixxxlibPath` (default `mixxxlib`), `settingsPath`, `libraryRoot`, `beetsConfig` |
| **Pair** | `pairId`, `enabled`, `~sourceProvider`, `sourceNoun`, `sourceContainerId`, `~libraryProvider`, `libraryNoun`, `libraryContainerId`, `note` (look-alike warnings live here) |
| **Tag Mapping** | `~container` (a source container note), `tagValue`, `enabled`, `~pair` (which pair's library the want is measured against; defaults to the only enabled pair, required when several are enabled) |
| **Crate Rule** | `crateName`, `criteria`, `matchMode`, `enabled`, `~generatedCrate`; family form: `family`, `tagPrefix`, `minSize`, `maxSize`, `namePattern`, `separator`; system-written `members`, `missing` (second cycle) |
| **Binding** | `kind` (`match` or `notMatch`), `sourceItemId`, `libraryItemId` (multi), `~song`, `note` |

Each type's identity is its natural key — `providerName`, `pairId`, `~container` + `tagValue`, `crateName`, `sourceItemId` — never its title. Titles are canonical and tool-owned (`Spotify (source)`, `Worldbass: Spotify playlist → Mixxx crate`, `World Bass → color/white`): `setup --add-*` writes them, `setup --refresh-views` repairs them, `validate` reports drift as `config-title-drift`. (Revision 6; supersedes the title-keyed idempotency guard, contract amendment 6.)

Configuration notes are read through the interface and written only by `setup` (initial examples) and, for the two system counts on rules, by `crates plan`.

### 6.3 Tags and tag mappings

Two labels, two owners. **`tag`** holds mapped values and is system-owned: sync computes, per song, the set of `tagValue`s of the enabled mappings whose container the song is in, and sets `tag` to exactly that set, adding and removing values and reporting both. **`ownerTag`** holds hand-added values and is never written by the tool. Crate rules (`tag:` in §11) match either label.

**Mapping containers are source containers: their songs are wanted.** A tag-mapping container is fetched and diffed like a pair's source container, against the library container of the pair its `~pair` names. A song in the white playlist that is not in the main playlist gets a song note, `color/white` in `tag`, `~wantedIn` the white playlist, and enters the gap and the research queue exactly as any other wanted song does. Dragging a track into a colour playlist therefore both classifies it and asks for it. A song in several wanted containers has one note and every container in its memberships.

## 7. Providers

Per [Provider Adapter Interface](#root/xFj3HNvX7zpe/sWwsCd2ilJCf/JUuNugEVT398); unchanged from TuneTracker except the Mixxx implementation.

### 7.1 Adapter contract

*   `describe() → AdapterCapabilities` — a frozen record: `roles` (which of `source`, `library` it can play), `nouns` (the container nouns it serves), `signals` (which ranking signals it can supply: `top_tracks`, `saved`, `recently_played`, `container_recency`, `artist_affinity`), `writable_membership` (whether it can set a container's members).
*   `list_containers(noun) → [ContainerInfo]`, `fetch_container(noun, id) → Snapshot`, `fetch_signals() → Signals`.
*   `set_members(noun, id, track_ids)` — second cycle, only when `writable_membership`; absolute, not incremental.

Snapshots are JSON files with a `content_hash` excluding the timestamp. The canonical record is unchanged from TuneTracker.

### 7.2 Capabilities and membership

Adapter capabilities are consumed in three places: **scoring** renormalises weights over the signals the adapter declares and records them in `scoreBasis`, which is why scores from different providers are never compared; **fetch** refuses `--signals` for an adapter that declares none (exit 2); **crate generation** (cycle two) refuses an adapter without `writable_membership` (exit 2). A pair whose provider cannot play the role it is given is a validate finding.

**Membership is data, not a capability.** `fetch_container` returns the container's metadata plus an ordered list of canonical records, one per track; that list is the membership. Sync derives each song's `wantedIn` from source-container snapshots and `playableIn` from library-container snapshots, and everything downstream (direction, the gap, mapped tags, the memberships handed to the backend in §4.2) is computed from those two sets.

### 7.3 Adapters

*   **Spotify** (source): direct Web API with the owner's refresh token from `credentialFile`; `/v1/playlists/{id}/items` with the `item` payload key; signals: top tracks (three ranges), saved tracks (cached seven days), recently played; episodes and local files skipped. **Rate limit:** one token bucket for the whole process, at `rateLimitPerMinute` from the provider note, default 30; the adapter never sends more requests in any sliding minute than that value. A 429 backs off for the `Retry-After` period and halves the bucket for the rest of the run. Every request is counted in the fetch report. Credential loss follows TuneTracker's `docs/FALLBACK.md`. Declares: roles `source`, nouns `playlist`, all five signals, membership not writable.
*   **Mixxx** (library): subprocess calls to `mixxxlibPath` with `--json`: `info` (verify schema, carry `schema_unverified`), `crate list`, `crate show CRATE --tracks`, `track list` (the whole-library container). The canonical record takes artist, title, album, duration, bpm, key, Mixxx track id, path, `fs_deleted`; paths are checked on disk. Reads while Mixxx runs carry `mixxx_running` into the snapshot and the report. mixxxlib exit codes map to adapter errors by name; exit 5 is relayed as "close Mixxx and retry". Declares: roles `library`, nouns `crate`, `playlist`, `library`, signal `artist_affinity` (from library counts), membership writable from the second cycle through `crate create` and `crate set-tracks --yes`.

## 8. State

Per [State and Persistence](#root/xFj3HNvX7zpe/dEEBaWC0keZc/3SeWh4qDNqin). Under `$XDG_STATE_HOME/tinkertune/` (`~/.local/state/tinkertune/`) for the user-level marker, or next to a per-directory `TINKERTUNE.md`:

```
state/
  providers/<provider>/snapshots/<noun>-<id>.json   signals/*.json
  pairs/<pair>/diff.json
  index.json          record key → note id, type, hash of system attributes and memberships last written, mapped tag set last written
  leases.json         research leases, holder + expiry
  .lock               local lock, expires after an hour
reports/<date>-sync.md
```

The index is updated after every individual create and after every applied plan, never only at the end. `tinkertune index rebuild` walks the library by template and reconstructs `index.json`; hashes are taken from what is found, so the first sync afterwards cannot report hand edits. Bindings and links are notes, not state. There is no offline mode: every command needs the backend.

## 9. The pipeline

Unchanged from TuneTracker's `docs/DESIGN.md` §6–§12 except where this section says otherwise. The repository carries `docs/MATCHING.md` verbatim and a single `docs/SCORING.md` with the weights and tiers; this spec does not restate numbers that live there.

### 9.1 Fetch

`tinkertune fetch [--role source|library] [--signals] [--all] [--pair ID]` writes snapshots; it interprets nothing. Containers named by enabled pairs and by enabled tag mappings are fetched. The fetch report lists requests made per provider against the configured rate.

### 9.2 Match

`docs/MATCHING.md` verbatim: NFKD normalisation, the artist splitter, the four trap fixtures; a match is an identical normalised title and a shared artist, or nothing. ISRC collapses duplicate releases. Precedence: binding notes, then ISRC, then normalised match. Near misses are listed in the report for the owner.

### 9.3 Rank

`docs/SCORING.md`: the five signals and their weights, the four tiers, ordering within a tier by score then ISRC, renormalisation over the signals the adapters declare, `scoreBasis`, and the rule that scores from different bases are never compared. Container recency uses the earliest `addedAt` across the song's wanted containers. Signals refresh only on `fetch --signals`; `sync --freeze-scores` pins the queue.

### 9.4 Sync and the state machine

`tinkertune sync [--dry-run] [--freeze-scores]` opens the library, reads current records in bulk, computes the diff from snapshots (every wanted container, pair sources and mapping containers alike, against its pair's library container), applies bindings, builds the write plan (§4.2) covering songs, albums, artists, containers, memberships, tags, Sync details notes and the dashboard text widgets, applies only the operations whose target differs from the current state, writes the report, then runs validate. A second sync over unchanged inputs applies zero operations.

State machine: `missing → sourced` (either; `link add` records it as `agent`, and the owner path is `link restore` or `transition`, widened by R29 so an owner may record a source without an agent), `sourced → acquired` (owner), `missing → acquired` (owner, bought without research), `acquired → imported` (agent, after beets import verified), `imported → playable` (agent, row in the paired library container), `sourced → missing` (owner, every link rejected), any → `unavailable` (needs `statusNote` and `recheckAfter`). `tinkertune transition NOTE STATUS --actor owner|agent` refuses anything else with exit 8. **Exception:** sync advances `status` to `playable` when the song's row is in the paired library container, and reports it. Where the backend has `collection_views`, the Pipeline is a Table view sorted tier → score desc → ISRC, with `status`, `tier`, `score`, `direction`, `addedAt` and `tag` declared as columns; the Board view (grouped by `status`) remains a view the owner can switch to, not the default, and a drag on it is not a transition affordance the tool supports: `validate` reports a status moved along a non-owner edge and the next sync tags the note `tinkertune/invalid`. (Revision 6.)

### 9.5 Validate and status

`validate` runs every check TuneTracker's `validate.py` runs, translated to attributes: required attributes per type, enum values, state-machine invariants, link shape (pages only), duplicate ISRCs, containers keyed by noun; plus the new ones: a note of a type without `~template`, an inheritable label, a tool-owned view missing a label it needs, an illegal status edit, a Links note that does not parse as JSON, a Trilium version that differs from the recorded one, a tag mapping with no resolvable `~pair`, a pair whose provider cannot play its role, and, where the backend has `multi_parent`, a clone branch without its relation or a relation without its branch. It never writes; exit 4 on findings. `status [--bundles]` prints the burn-down by tier and state, the next tracks, and bundles, with a per-container breakdown of the gap so the colour playlists' contribution is visible; it points at the dashboard.

### 9.6 Queue, links, research, import

`queue --limit N [--tier A] --json` selects `missing`, not excluded, `recheckAfter` due, ordered tier → score → ISRC, and leases the batch for an hour. `link add NOTE --url … --release-scope … --source-type … --trust … --quality … --formats … --price … [--note …] [--covers-isrcs …] [--unverified …] [--override …]` appends a link to the song's Links note and advances `missing → sourced`; a trust-1 source lands as rejected, and a direct file URL is a candidate with `link_kind` "file" (R30); an unparseable Links note is refused, never overwritten. **R32 (2026-12-04):** before writing a candidate it has not seen, `link add` makes one GET of the page (`tinkertune/pagefetch.py`) and judges it with `core/storepage.py` against the song's `title`, `artistNames`, `isrc` and `durationMs`. `ok` records; `wrong-release` refuses (exit 8) unless the owner passes `--override "<reason>"`; `dead` (404/410) refuses; `blocked` (401/403/429/503, a challenge page, a network error), `unreadable`, `uncheckable` and `suspect-release` refuse unless `--unverified "<what was seen on the page>"` is given. The verdict is stored on the link as `verification` (`{verdict, detail, checked_at}`, plus `override` when one was used) and the reason as `unverified_reason`; both are identity fields, never amended. A link already recorded or rejected on sight is not fetched; a direct file link gets one HEAD, stored and never gated. `--covers-isrcs` is accepted only on a page that verifies `ok`, and each covered ISRC must resolve to a song that passes the same audit against the same page. Design: `docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md`. `link reject NOTE --url … --reason …` marks a link rejected; `link restore` (R29) is the only way back, and only while no live hard rule still rejects it. `link add` of a URL already recorded as rejected is refused (exit 8, naming `link restore`), and of a recorded candidate writes nothing and never moves status. `link restore NOTE --url … --reason …` returns a rejected link to `candidate`, refusing anything a live hard rule still rejects. `link amend NOTE --url … --reason … [--price …] [--formats …] [--note …] [--release-title …] [--covers-isrcs …] [--release-scope …] [--source-type …] [--trust …] [--quality …]` corrects what was recorded *about* a link whose page is right (revision 9): it refuses every identity field and `status`, refuses an amendment that would newly trip a hard rule (exit 8, naming `link reject`), reports a malformed flag value as usage (exit 2), is `unchanged` when the entry already reads as asked, and keeps the old value and the reason in the entry. It exists because `link add` on a URL already recorded writes nothing and a Links note may not be hand-edited, so a mis-recorded price could only be corrected by rejecting a correct page. The Links JSON shape is TuneTracker's `links[]` entry, unchanged except for `amendments` (revision 9) and, under R32, `verification` and `unverified_reason` (revision 10); a link without the R32 keys is legacy, not malformed. The research and import skills keep TuneTracker's procedures and hard rules; `import` reads `libraryRoot` and `beetsConfig` from the Mixxx provider note. Research preferences (R33): the research skill's taste lives in its Default preferences section, and a library overrides it from an owner note titled `RESEARCH.md`, a direct child of the library root, found by title through a structural walk and carrying no tool label, so sync, validate and prune never touch it. `prefs research [--json]` prints it (read-only, no lock); `--init` creates it once, holding only the section headings with each default as a comment, and refuses if it exists. Two such notes refuse with exit 8, naming both. The tool never writes the note again.

## 10. Command surface

`tinkertune setup [--write-marker NOTEID] [--refresh-views]`, `backend`, `fetch`, `sync`, `validate`, `status`, `queue`, `link add|reject|restore|amend`, `prefs research [--init] [--json]`, `transition`, `index rebuild`, `unlock [--force]`, `test`. Global options: `--trilium` / `--obsidian`, `--pair ID`, `--json` on reporting commands, `--dry-run` on writing commands. No command ever prompts.

| Exit | Meaning |
| --- | --- |
| 0 | ok |
| 1 | internal error |
| 2 | usage, including an operation the configured adapter does not support |
| 3 | no library: no marker for a writing command, several candidate libraries (listed), or nothing found; also a named note or link not found |
| 4 | validate found problems |
| 5 | locked (holder and expiry in the message) |
| 6 | backend unreachable, or below the minimum version |
| 7 | capability unsupported: the stop-and-ask case; the message names the feature and the capability (§4.4) |
| 8 | transition or link refused (illegal edge, wrong actor, rejected URL, an amendment or restore a live hard rule refuses, a page `link add` could not verify — R32, two notes titled RESEARCH.md or `prefs research --init` when one exists (R33)) |
| 9 | provider error (credential, rate limit exhausted, mixxxlib failure, with mixxxlib's code relayed) |

Second cycle adds `crates plan|apply`.

## 11. What the schema anticipates for cycle two

Per [Classification and Crate Generation](#root/xFj3HNvX7zpe/dEEBaWC0keZc/MVcsxobGyQ2p): the Crate Rules collection and template exist; the `criteria` language (`tag:` matching `tag` or `ownerTag`, `in:`, `status:`, `bpm`, `key`, `AND`/`OR`/`NOT`, parentheses) and the combinations family are specified there; generated crates become Library Container notes labelled `#generatedBy`; `crates apply --yes` is one command the tool drives to completion over the adapter's `set_members`, stopping at the first failure. Rule membership is intersected with songs that have a `mixxxTrackId`, which the whole-library container (§6.1) guarantees for every Mixxx track. Nothing in the first cycle may make any of that harder.

## 12. Skills

Per [Skills](#root/xFj3HNvX7zpe/dEEBaWC0keZc/jG05MJK418n0). A Claude Code plugin in the repository with a local marketplace manifest. Every skill begins with `tinkertune backend` and handles exits 3, 5, 6 and 7 by asking the owner, never by retrying blindly. `setup` is the only skill that creates a library; it asks for the parent note, runs `tinkertune setup`, then asks for the first provider and pair and creates their configuration notes through the command. `research` and `import` are the only skills with judgement and carry TuneTracker's rules verbatim (pages never files (retired by R30, 2026-11-16: a direct file link is recorded, and downloaded and imported only on the owner's yes), never re-propose a rejected link, FLAC-only rejected (retired by R29, 2026-11-10: format is no longer a hard rule), prefer releases that clear several queued tracks, never download unasked (a standing yes the owner wrote in RESEARCH.md is asking, written down: R33), never set status by hand, run sync yourself afterwards).

## 13. Code structure

```
src/tinkertune/
  cli/            Typer app; one module per command; exit-code mapping in one place
  core/           records (incl. memberships), normalize, match, score, state_machine, diff, plan (write-plan builder), features (the §4.4 table), report, values (canonical serialisation), prefs (research preference sections, R33)
  backends/       interface.py (incl. Capability), trilium/ (etapi client, notes/attributes/branches mapping, views, templates/), fake.py
  providers/      interface.py (incl. AdapterCapabilities), spotify.py, mixxx.py (subprocess over mixxxlib), ratelimit.py, snapshot.py
  config/         marker (TINKERTUNE.md), selection, library config records
  pagefetch.py    the one module that requests a third-party page: link add (R32) and tools/link_audit.py
  state/          index, leases, lock
skills/           setup, fetch, sync, validate, status, research, import (SKILL.md each)
.claude-plugin/   plugin.json, marketplace.json
tests/            fixtures/ (trimmed real snapshots, a fake-backend library, a 500-song timing fixture), conformance/ (backend suite)
tools/            owner-run maintenance scripts that are not commands (revision 9): link_audit.py
docs/             README, PROVIDERS, MATCHING (verbatim from TuneTracker), SCORING, FALLBACK
```

**Why `tools/` is not `cli/`.** A script belongs here rather than as a command when it needs something the command surface promises never to do. Since R32 one command does fetch a store page — `link add` makes exactly one request, to the page it is about to record, through `pagefetch.py` — but `link_audit.py` fetches every link in the library and its verdicts depend on pages it did not just record; `validate` is local, offline and deterministic (§9.5), and `fetch` talks only to configured providers. Everything in
`tools/` reads the library read-only and writes nothing — the audit prints the `link amend` and
`link reject` commands it would run and stops, so a page it misread cannot write itself in, and
where it cannot tell (`suspect-release`) it prints no command at all rather than converting its
own uncertainty into the owner's deletion. The logic that decides anything lives in `core/`
(here, `core/storepage.py`) and is tested without the network; the script holds the fetch loop
and the report.

**What ports from TuneTracker and what does not.** Port with light edits: `normalize`, `match`, `score`, `state_machine`, `diff`, `snapshot`, `ratelimit`, `bindings` (logic only), `adapters/spotify`, `adapters/base`, the fixtures under `tests/fixtures/spotify` and `tests/fixtures/mixxx`. Rewritten for the new storage: `notes`, `domain_notes`, `index`, `frontmatter`, `notefile`, `layout`, `vault`, `vocabulary`, `validate`, `sync`, `status`, `migrate` (dropped), `adapters/mixxx` (now over mixxxlib).

## 14. Testing

*   **Fixtures, never live APIs.** Trimmed real Spotify and mixxxlib JSON under `tests/fixtures/`; the mixxxlib subprocess is stubbed by a fake executable that replays fixtures and exit codes; the Spotify adapter is tested with a fake HTTP layer that asserts the bucket never exceeds the configured rate in any sliding minute. Store pages are never fetched: an autouse fixture in tests/conftest.py replaces `pagefetch.get` and `pagefetch.head`, serves the pages a test registers, and answers every other URL with a network error, which verifies as `blocked` (R32).
*   **The whole pipeline runs against the Fake backend** from fixtures: fetch → diff → sync twice (second run applies zero operations), a sync interrupted after a create and resumed without duplicates, hand-edit detection, value canonicalisation round trips, mapped tag add and remove with owner tags untouched, a song in a mapping container but not the pair's source container getting `~wantedIn` and a queue position, a song in several wanted containers getting one note and, with `multi_parent`, several clones, the same fixture with `multi_parent` off producing relations only and no exit 7, `setup` with `collection_views` off exiting 7 and naming `views.collections`, every transition and every refusal, validate findings, queue leasing, link rules including an unparseable Links note, status and bundles, membership ordering, last-branch refusal inside the Trilium backend.
*   **Conformance suite** for backends: create, find, attributes, memberships, system note, links, views, lock, capability declaration; the Fake backend passes it by definition; the Trilium backend passes it against a throwaway Trilium instance when `TINKERTUNE_TEST_ETAPI_URL` is set, otherwise the suite is skipped, never faked.
*   **Timing test:** a 500-song fixture through the Fake backend and, when the live suite runs, through Trilium, reporting operation counts and wall time, so ETAPI volume is measured before anyone optimises it.
*   **Independence tests** as in TuneTracker: no provider name in `core/`, and no backend name or capability check in `core/` outside `features.py`.
*   **Selection order** tests cover every branch of §3, including the two-flags error, the several-libraries case, and a writing command without a marker, and the user-level marker fallback with its separate state root.

## 15. Open items carried forward

*   ETAPI client choice (§4.3), decided in the plan.
*   Which collection settings are labels and which are attachments (§5.3), verified in the plan against the pinned Trilium version; the spec promises only labels.
*   The minimum Trilium version, pinned in the plan to the version that has dashboards and Preact render notes.
*   Whether `#archived` on Sync details and Links hides them where wanted without hiding them from `validate`: yes, and that is the problem — the hiding is correct for the tree and for search, and the Sources dashboard (revision 8) supplies the reachable surface its absence left missing.
*   Second-cycle items listed in [Classification and Crate Generation](#root/xFj3HNvX7zpe/dEEBaWC0keZc/MVcsxobGyQ2p).

## 16. Revision history

*   **Revision 1, 2026-10-09:** first condensation of the Design subtree.
*   **Revision 2, 2026-10-09:** design review applied. Create idempotency through `find` and per-create index writes; add-before-remove branches and last-branch refusal; canonical attribute values; mapped tags moved to `tag` with owner tags in `ownerTag`; the command never prompts and writing commands require a marker; `unlock --force`; `missing → acquired` owner edge; no offline mode and no cache (Trilium is required); the whole-library container; clones named as a deliberate second copy with a validate check; `set_system_note` generalised; refused transitions and provider errors get their own exit codes; ETAPI volume measured by a timing test; children hidden from the tree; attachment-stored view settings left to the owner; Trilium version pinned and recorded; port list split into reusable and rewritten; Links parse check; numbers moved to `docs/SCORING.md`; Spotify rate limiting with a hard ceiling.
*   **Revision 3, 2026-10-09:** colour-only songs are wanted. Tag-mapping containers are diffed like pair sources against the library of the pair the mapping names (`~pair` on the mapping); their songs get `~wantedIn` and enter the queue; the `~taggedBy` relation and the tagged-but-not-wanted count are removed; `addedAt` and container recency use the earliest across wanted containers; `status` breaks the gap down per container.
*   **Revision 4, 2026-10-09:** Spotify `rateLimitPerMinute` defaults to 30 and there is no hard maximum; the configured value is the limit the adapter enforces.
*   **Revision 5, 2026-10-09:** capabilities made precise. The write plan carries **memberships**, not parents; the backend renders them as relations always and as clones only when it has `multi_parent`, so the parent fallback is gone and a relations-only backend is a complete representation, not a workaround. New §4.4 defines backend capabilities, the feature table, and the exit-7 gate; new §7.1–7.2 define `AdapterCapabilities` and state that membership is data from `fetch_container`, with `set_members` as the cycle-two write. `validate` checks branches only where `multi_parent` exists; a backend-independence test joins the provider-independence test.
*   **Revision 6, 2026-10-14:** the five out-of-band fixes recorded under *Out of Band Fixes → Before Cycle 2*. The Pipeline is a Table with declared columns and the queue's sort (§5.1, §9.4); template definitions are files in the repository (§5.2); all six dashboard widgets are tool-written text notes after Trilium 0.106.0's render sandbox failed to resolve `preact/hooks` (§5.1, §5.3); configuration notes are keyed by their natural attribute and their titles are canonical and tool-owned, superseding contract amendment 6 (§2.2, §6.2); the library marker lives at `~/.config/tinkertune/TINKERTUNE.md` with state under `~/.local/state/tinkertune/` (§3, §8, §14).
*   **Revision 7, 2026-10-15:** `interactive_widgets` and the `dashboard.widgets` feature are retired (§4.4). Revision 6 made all six dashboard widgets tool-written text notes, so no feature needs a view that can run code any more; the capability and the feature it gated are removed rather than left declared with nothing behind them.
*   **Revision 9, 2026-10-22:** `link amend` and the `amend_link` zone operation (§4.2, §9.6, §10). Append-only is restated as a property of the link *set*, not of each entry's every field: one entry's non-identity fields may be corrected, through one bounded operation that records the old value and a reason, and that refuses `url`, `link_kind`, `status`, `rejected_reason`, `found_at` and any change that would newly trip a §10 hard rule. The gap it closes was real and unfixable: `link add` on a recorded URL writes nothing, a Links note may not be hand-edited, and four prices in the owner's library with a dropped leading digit could therefore only be corrected by rejecting four correct pages. The Sources dashboard additionally reads a price's currency rather than assuming dollars, and pages its bundles table (dashboard design revision 2). `tools/link_audit.py` and `core/storepage.py` join the tree (§13): they audit each recorded link against its own store page — release identity first, price second — which is how those counts came to be measured rather than estimated, and how fourteen links pointing at a different release than they claimed were found at all.
*   **Revision 10, 2026-12-04:** R32, research link accuracy (§1.1 "Never", §9.6, §10, §13, §14). `link add` verifies the candidate page it records against the song before writing it and stores the verdict on the link; a page it cannot check is recorded only with a stated `--unverified` reason, which the Sources table and dashboard show the owner; `--override` on a wrong-release page is the owner's only; `--covers-isrcs` is verified song by song. `core/storepage.py` gains per-track durations and performers (a title match more than 3 s off is suspect; a same-artist title miss with one track within 1 s and a near-spelled title is ok, and length alone never rescues a title (amended 2026-12-07); a compilation entry by another performer is wrong) and a `blocked` verdict, which `tools/link_audit.py` now reports instead of `dead` for 401/403/429/503, alongside a separate price column. The Links JSON gains `verification` and `unverified_reason`. Measured cause: 14 of the owner's 18 rejected links were pages selling something else, and on 2026-12-04 the audit verified none of 9 live candidates. Design: `docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md`.
*   **Revision 8, 2026-10-20:** the `Sources` dashboard widget — a render note on the vanilla jQuery path with an archived HTML view child written by `sync` and a shipped frontend-script child — joins the seven text widgets (§5.1, §5.3); three roles join the required set; `validate` gains four structural warnings; the `#archived` open item is resolved. Design: `docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md`.
*   **Revision 11, 2026-12-04:** research preferences (R33). The research skill's taste (wave, sources per track, store spread, where to search, ranking, page access, free gates, bundles vs singles, format preference, queue, after the wave, direct files, report, tone, spending) moves into a Default preferences section, and a library overrides it from an owner-written `RESEARCH.md` under its root, read by `prefs research` and created once by `prefs research --init` (§9.6, §10). Two new backend methods find and create that note structurally (§4). The note may grant a standing yes for free direct files, bounded by a floor no preference widens (§1's R30 text amended). Hard rules, verification and the trust/quality scales are not preferences. Design: `docs/superpowers/specs/2026-12-04-research-preferences-design.md`.
