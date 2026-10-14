---
name: setup
description: Create a new TinkerTune library in Trilium (or point TINKERTUNE.md at one that already exists), register providers and pairs, and wire up colour-playlist tag mappings. Use when the owner wants to start tracking a new library, add a provider or pair, or track an additional "colour" playlist alongside the main pair.
---

# tinkertune:setup

Runs `tinkertune setup [flags]`. This is the only skill that creates configuration
notes; every other skill assumes a library and at least one enabled pair already exist.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `tinkertune`.
- **Project directory:** holds `TINKERTUNE.md` (the marker pointing at the active library),
  `state/` (snapshots, index, locks, leases — never hand-edited), and `reports/` (one Markdown
  report per sync). Run commands from here.
- **The library itself lives in Trilium, not on disk.** Read it with the Trilium MCP tools
  (`search_notes`, `get_note`, `get_attributes`, `get_subtree`, …), never by guessing note ids.
  `tinkertune` is the only thing that writes a note (§2.1); this skill reads through the
  Trilium MCP server and records through the `tinkertune` command — it never calls an MCP
  write tool itself.

## Backend first

`tinkertune backend` says what is active, if anything. Handle these before doing anything else:

- **exit 3** — no library yet. That is the normal starting point for this skill; continue below.
- **exit 5** — locked. Say who holds it and when it expires (`tinkertune backend --json` →
  `lock.holder`/`lock.expires_at`); never run `unlock --force` without the owner's say-so.
- **exit 6** — Trilium is unreachable or below the version floor this tool requires. Say so
  and stop; there is no offline mode to fall back to.
- **exit 7** — a feature this run needs (`dashboard.widgets`, `views.collections`) is
  unsupported by the backend's capabilities. Quote the feature and the capability named in
  the message, and ask the owner whether to continue on Trilium anyway (static text widgets
  instead of live ones) or set up an Obsidian vault instead. Never work around it.

## Procedure

1. If `tinkertune backend` already shows a library active, confirm with the owner before
   adding anything — this skill can register a second provider or pair onto an existing
   library, but should never silently create a second library.
2. **Creating a new library:** ask the owner where it should live, then use the Trilium MCP
   `search_notes` tool to search by title for candidate parent notes and let the owner pick
   the exact note id — never guess or invent one.
3. `tinkertune setup --parent <noteId> --title "<title>"` (add `--etapi-url <url>` if this
   Trilium is not on the default `http://localhost:8080/etapi`). This creates the library note
   tree, the tool-owned roles (Songs, Albums, Artists, Containers, Pipeline, the dashboard
   widgets), and writes `TINKERTUNE.md` for this project directory.
4. **Relay the manual dashboard step from `docs/TRILIUM.md`.** The widget layout and Table
   view columns are owner arrangement, made once and never touched by the tool again — tell
   the owner to open the library note, confirm the six dashboard widgets render (Burn-down,
   Next up, Bundles, Last sync, Validation findings, Quick links), arrange the layout once, and
   watch for a JSX error mentioning `preact/hooks` on the three live widgets — that specific
   failure mode is still an open, unresolved item (`docs/TRILIUM.md`'s Fallback section), not
   something this skill can fix for them.
5. **Ask for the first provider** (name, adapter `spotify`|`mixxx`, the role it plays, and the
   container nouns it exposes), then create it:
   ```
   tinkertune setup --add-provider providerName=<name> adapter=<spotify|mixxx> roles=<source|library> nouns=<playlist|crate,playlist,library> credentialFile=<path> rateLimitPerMinute=<n>
   ```
   For a Mixxx provider, ask for `mixxxlibPath` (default `mixxxlib` on `PATH`), `libraryRoot`,
   and `beetsConfig` instead of `credentialFile`/`rateLimitPerMinute`.
6. **Ask for the pair** (which provider is the source, which is the library, and which
   container on each side), then:
   ```
   tinkertune setup --add-pair pairId=<id> sourceProvider=<name> libraryProvider=<name> \
     sourceNoun=playlist sourceContainerId=<id> libraryNoun=<crate|library> libraryContainerId=<id> enabled=true
   ```
7. **Colour playlists** — an additional Spotify playlist tagged to one tag value, tracked
   alongside the pair's own source container. Its Source Container note must already exist
   with `containerId` set (that is all `--add-tag-mapping` itself looks up by:
   `s.backend.list("source_container")` matched on `attributes.get("containerId")`), **and**
   two more attributes — `provider` (the provider name) and `containerNoun` (e.g. `playlist`)
   — that the *next* `sync` needs to resolve the container (`wanted_containers()` reads
   `provider`/`containerNoun` straight off the note to build its reference), so all three
   should be set together even though only one of them gates `--add-tag-mapping` itself.
   The owner creates that note in the Trilium UI under **Source Containers** (the collection
   applies the Source Container template automatically). The template's full attribute list is
   the file `src/tinkertune/backends/trilium/templates/source_container.json` in this
   repository — read it from there rather than describing attributes from memory; the three the
   owner must fill in are `provider`, `containerNoun` and `containerId`. Once it exists:
   ```
   tinkertune setup --add-tag-mapping container=<containerId> tagValue=<value> pair=<pairId> enabled=true
   ```
   The next `fetch`/`sync` fills in and verifies the rest of that note's system attributes from
   the real snapshot.
8. Suggest `tinkertune:fetch` and then `tinkertune:sync --dry-run` as the next step.

## Constraints

- Never create a library note, provider, pair, or tag mapping the owner has not explicitly
  asked for by name — this skill writes configuration the whole rest of the pipeline trusts.
- Never type or guess a credential file's contents; only its path.
- `setup` itself never prompts (§2.9) — every decision it needs is a flag on the command line.
  The prompting happens here, in conversation with the owner, before the flag is chosen.
- `--refresh-views` is safe to suggest any time the dashboard looks wrong; it recreates
  tool-owned labels/widgets and never disturbs the owner's widget arrangement or real content.
