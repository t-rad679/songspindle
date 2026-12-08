---
name: import
description: After the owner has downloaded tracks, match each audio file to its sourced/acquired song note (flagging anything ambiguous instead of guessing), then on the owner's go-ahead run the beets import, verify the file landed on disk, and advance the note to imported. Use when the owner says they bought or downloaded tracks and wants them into the library. Narrow judgement; never writes to the Mixxx database.
---

# songspindle:import

Closes the loop for tracks the owner has acquired. Match → confirm → import → verify →
transition. Library-container insertion is **not built**; this skill stops at `imported`
and prints what to add to the library container by hand.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `songspindle`.
- **Marker and state:** `~/.config/songspindle/SONGSPINDLE.md` points at the active library;
  `~/.local/state/songspindle/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/songspindle/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium.** Read song notes with the Trilium MCP tools
  (`get_note`, `get_attributes`); every write goes through `songspindle transition` — never an
  MCP write tool, never by hand.
- **`libraryRoot` and `beetsConfig` live on the Mixxx provider note**, not in a local config
  file — read them with the Trilium MCP `get_note`/`get_attributes` tools before running
  anything that imports a file.

### The beets config this skill requires

```yaml
plugins: convert
convert:
  auto: yes
  never_convert_lossy_files: yes
  delete_originals: yes
  format: aiff
  formats:
    aiff:
      command: flac2aiff $source $dest
      extension: aiff
```

`never_convert_lossy_files` is what leaves an MP3-only release alone — transcoding a lossy
source gains nothing and MP3 plays on every CDJ ever made. `delete_originals` is the
convert-and-replace decision. The owner's path template ends in `$format`, so the result
places itself in `AIFF/` with no path logic. `flac2aiff` lives in the `env` repo at
`~/src/env/bin/flac2aiff` and preserves bit depth; `command: ffmpeg …` directly would
silently truncate 24-bit sources.

## Backend first

- **exit 3** — no `SONGSPINDLE.md` here or in `~/.config/songspindle`. Ask the owner which library to use, or offer
  `songspindle:setup`.
- **exit 5** — locked (`transition` is a writing command). Say who holds it and when it
  expires; never `unlock --force` without the owner.
- **exit 6** — Trilium unreachable or too old. Say so and stop.
- **exit 7** — a needed feature is unsupported. Quote the feature and capability named; ask
  whether to set up Trilium or Obsidian; never work around it.
- **exit 8** — a transition was refused (e.g. `imported` without a verified path, or
  `acquired` on a note the owner has not confirmed buying). Read the message; it names the
  rule.

## Inputs

Paths to downloaded files or a folder of them (typically a release zip already unzipped).
The owner points; this skill never downloads.

## Procedure

1. **Build the candidate set — narrow on purpose.** Only song notes with `status` in
   `sourced` or `acquired` are matching targets: `songspindle queue --status sourced,acquired --json`
   (or read the equivalent notes directly through the Trilium MCP tools if the owner wants a
   specific one). Read each candidate's title, artist names, album name, duration, ISRC, and
   its Links note's `releaseTitle` for the release it was bought from.
2. **Read the files' tags** (`beet`, or `ffprobe`/`mutagen` if available): title, artist,
   album, ISRC if present, duration. Never play or transcode them.
3. **Match each file → one note**, in this order of evidence: ISRC tag equal · normalised
   title equal *and* a shared artist (`docs/MATCHING.md` — reproduce the rules exactly, never
   a fuzzy guess) · duration within ±2 s as a tie-breaker only. **Report every match** as a
   table: file → note → evidence.
4. **Flag, do not choose.** Any file that matches zero notes, or more than one (original vs.
   remix vs. VIP; the same track on two releases), goes in an "ambiguous" list with the
   alternatives. The owner picks. A silent wrong pick corrupts the library.
5. **Wait for the owner's trigger** before importing. Then, per file, run the import the way
   the owner's beets config expects — read `beetsConfig` and `libraryRoot` off the Mixxx
   provider note first. Prefer importing a whole release directory at once; beets is
   album-oriented and the release stays together.
6. **Verify on disk** — find the imported path (`beet ls -p <query>`) and check it exists.
   Only then:
   ```
   songspindle transition <songIdentity> acquired --actor owner      # only if still `sourced`, and only if the owner confirms they bought it
   songspindle transition <songIdentity> imported --actor agent --file-verified "<libraryRoot>/…"
   ```
   `acquired` is the **owner's** edge: run it only when they have said they obtained the file.
   `imported` is refused without a verified path.
7. **Library-container insertion is gated and not built.** Print the imported paths and tell
   the owner to add them to the library container (crate/playlist) in Mixxx by hand. After
   they rescan and re-add, the next `songspindle:sync` sees the row in the library snapshot,
   advances `status` to `playable`, and reports it. Do not write to the Mixxx database, ever.

## Constraints

- No fuzzy matching thresholds. Equal-or-not, with the human deciding the rest.
- Never rename, move, or retag files outside beets' own import.
- Never edit a song note by hand; `songspindle transition` is the only writer.
- A FLAC file is converted to AIFF by beets' `convert` plugin during import; the FLAC does
  not enter the library (R29). Refuse the import, naming the missing key, if the owner's
  `beetsConfig` does not configure `convert` — importing a FLAC into the library would
  break the invariant that every library row is CDJ-playable, which is the invariant that
  replaced the research-side hard rule.
