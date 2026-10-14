---
name: research
description: Find legitimate download PAGES for the highest-priority tracks the owner loves but cannot yet play, rate each source for trust and quality, prefer album/EP releases that clear several queued tracks at once, and record everything on the song notes. Use when the owner asks to research sources, work the queue, or find where to buy tracks. The only TinkerTune skill that exercises judgement. Never downloads anything.
---

# tinkertune:research

Works the acquisition queue of the library. You find and assess sources; `tinkertune`
records them. The owner buys. Nothing here ever downloads audio.

## Where things are

- **Tool:** this plugin, installed from this repository's venv. The command is `tinkertune`.
- **Marker and state:** `~/.config/tinkertune/TINKERTUNE.md` points at the active library;
  `~/.local/state/tinkertune/state/` (snapshots, index, locks, leases — never hand-edited) and
  `~/.local/state/tinkertune/reports/` (one Markdown report per sync). Commands run from any
  directory.
- **The library itself lives in Trilium.** Read song notes and their Links children with the
  Trilium MCP tools (`get_note`, `get_note_content`, `get_attributes`); every write goes
  through `tinkertune link add`/`transition` — never an MCP write tool, never by hand.

## Backend first

- **exit 3** — no `TINKERTUNE.md` here or in `~/.config/tinkertune`. Ask the owner which library to use, or offer
  `tinkertune:setup`.
- **exit 5** — locked (a `link add`/`transition` is a writing command). Say who holds it and
  when it expires; never `unlock --force` without the owner.
- **exit 6** — Trilium unreachable or too old. Say so and stop.
- **exit 7** — a feature this run needs is unsupported. Quote the feature and capability
  named; ask whether to set up Trilium or Obsidian; never work around it.
- **exit 8** — a transition or link add was refused (illegal state edge, or a rejected link
  being re-proposed). Read the message; it names the rule that was broken.

## Hard rules (each one is enforced by `tinkertune link add`; break none of them by editing a Links note by hand)

1. **Pages, never files.** Every link is a human-visitable page the owner can buy or download
   from — a Bandcamp release page, a label store product page, a Beatport item, a free-
   download gate. A URL ending in `.mp3`/`.wav`/`.aiff`/`.flac`/`.zip` is recorded as
   `rejected`, not as a candidate.
2. **Never re-propose a rejected source.** Read a song's existing links — including rejected
   ones — before searching. Do not add a rejected URL again, and do not add another page on
   the same domain for the same track unless it is a genuinely different release.
3. **FLAC-only is not a candidate.** CDJs play AIFF, WAV, MP3. Record a FLAC-only page with
   `--formats flac` — it lands as `rejected` with the reason filled in, so it is never
   rediscovered.
4. **Check for an album/EP/compilation first** and prefer it when it covers more of the queue
   at comparable cost. Record **both** the release page and the track page when both exist;
   preference is expressed by order and `--note`, never by withholding an option. Never prefer
   a release that is mostly unwanted: a 12-track album covering one queued track at a higher
   total cost than the single loses.
5. **Record `--price`, `--formats`, and `--release-scope` on every link.** Unknown price is
   `"unknown"`, not blank.
6. **Do not download anything, ever** — not audio, not previews, not "to check the format."
   Read the page.
7. **Never set `status` by hand.** `tinkertune link add` advances `missing → sourced` itself
   when it appends a candidate. Nothing else moves status in this skill.

## Procedure

1. `tinkertune status --bundles` — bundles first: one release that clears several queued
   tracks is the best use of the owner's next ten minutes.
2. `tinkertune queue --limit 5 --json [--tier A]` — selects tracks with `status == missing`,
   not excluded, due for a recheck, ordered tier → score → ISRC, and leases the batch for one
   hour so a concurrent session will not duplicate the work. Set `TINKERTUNE_HOLDER` to a
   stable name if resuming a lease later matters.
3. For **each track, one at a time** (durable progress at the granularity of one track):
   a. Read its existing links from the queue JSON. Note every rejected URL and domain.
   b. Search the web: `"<artist>" "<title>" bandcamp`, then the label, then Beatport/Juno,
      then free-download gates. Source preference in this scene: Bandcamp free/NYP → artist
      free-download gate → label compilation → Bandcamp paid → label store → Beatport/Juno →
      SoundCloud free DL.
   c. On the page, confirm it is the **same recording** (remix name, edit, VIP, version) — DJ
      libraries are full of remix/original collisions. If unsure, say so in `--note`.
   d. Rate **trust** 1–5 (5 artist/label official; 4 Beatport/Juno/Bleep; 3 Hypeddit/Toneten/
      known aggregator; 2 unverified third party; 1 likely scam) and **quality** 1–5 (5 AIFF/
      WAV offered; 4 320 MP3; 3 256 or unstated; 2 evident transcode; 1 stream rip). Two
      independent numbers; never blend them.
   e. Record it:
      ```
      tinkertune link add <songIdentity> \
        --url "https://<artist>.bandcamp.com/album/<release>" \
        --release-scope album --release-title "<Release>" --source-type bandcamp \
        --trust 5 --quality 5 --formats aiff,wav,mp3 --price "$7 album / $1 track" \
        --covers-isrcs ISRC1,ISRC2 \
        --note "Official artist page. Album buy covers 4 queued tracks for $7 vs $4 separately."
      ```
      Use `--dry-run` first if anything is doubtful.
   f. If **nothing legitimate exists**, record the best rejected evidence (e.g. a scam page
      with `--trust 1`) so the dead end is remembered, and tell the owner the track may belong
      in `unavailable` — that transition needs their own `--status-note` and a
      `--recheck-after` date:
      `tinkertune transition <songIdentity> unavailable --actor agent --status-note "…" --recheck-after YYYY-MM-DD`.
4. `tinkertune queue --release` when the batch is done (leases also expire on their own after
   an hour).
5. **Re-render the notes — run the sync yourself, do not just suggest it.**
   `tinkertune sync --dry-run` then `tinkertune sync`. `link add` writes the links list but
   only `sync` rebuilds the rendered Sources section inside each note, so until this runs the
   dashboard and the note's own content lag behind what was just recorded.
   - Do it **after** step 4, so no lease is held while notes are rewritten, and never
     alongside a `fetch`.
   - Skip it only if no links were recorded at all; say so if skipped.
   - Expect UPDATEs confined to the notes just touched. A CREATE, or anything on a note not
     part of this batch, means something changed that was not done here — report it.
6. Report to the owner per track: what was found, the recommended link, price, formats, and
   any doubt about version identity. Mention the sync that was run: notes updated, and any
   status that advanced to `sourced`.

## Things to say, things not to say

- Scores are proxies for a play count the source provider does not expose — "high-signal,"
  never "most played."
- A `sourced` track is the owner's decision to make (`sourced → acquired` is owner-only). Do
  not urge; present options with prices.
