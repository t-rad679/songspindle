# Research link accuracy — design

Date: 2026-12-04 · Status: draft for owner review · New rule: **R32**

## Problem

Research records links that point at the wrong song. In the owner's library, 14 of the
18 rejected links were pages that sell something else: 12 on Beatport and 2 on OTOTOY,
every one carrying a numeric id and a slug that read correctly. One wrong release could
fan out across a whole release: 5 Maddy O'Neal songs, 4 CloZee songs and 3 Bass Temple
songs each carried a single bad page.

The checks that exist are all prose. `link add` fetches nothing. `tools/link_audit.py`
is described as "worth running", and on 2026-12-04 it verified none of the 9 live
candidate links:

- 6 came back `unreadable`, because a failed price read overwrote a release check that had run.
- 3 came back `dead` for an HTTP 403, and the tool printed a `link reject` command for each.

## Causes (from the review)

| # | Cause | Where |
|---|---|---|
| 1 | The dispatch prompt allows recording a Beatport page seen only in a search listing | `skills/research/SKILL.md:177-180`, contradicting hard rule 6 |
| 2 | Nothing checks a page at record time; verification is optional prose | `cli/link.py:add`, SKILL §Verification |
| 3 | "If you remain unsure, record the link anyway" | SKILL `:212-213` |
| 4 | Track-page verification is "grep for the artist", which proves nothing about the song | SKILL `:305` |
| 5 | The title is grepped over the whole HTML, so it matches carousels, meta tags, short titles and base titles | SKILL `:289-292` |
| 6 | Duration and ISRC never reach the checks; `storepage` drops durations | `core/storepage.py:page_release`, the TRACK block |
| 7 | A compilation match ignores which artist performs the matched track | `core/storepage.py:audit_release` |
| 8 | The bundle sweep and `--covers-isrcs` match on title alone | SKILL `:80-83`, `cli/link.py:add` |
| 9 | The prompt treats three links as a quota to fill | SKILL `:157-161` |
| 10 | `link_audit` reports a 403 as `dead`, and lets the price verdict hide the release verdict | `tools/link_audit.py:audit` |

## Decisions

### D1 — No grep (answers causes 4 and 5)

Verification is a structured read of the page or nothing. A grep looks like evidence and
isn't: it hits recommendation carousels, `<meta>` tags and the search text echoed back,
and a title like "Fly" or "Bad" appears on almost any page. A generic replacement (a
JSON-LD/OpenGraph reader) was considered and dropped for now. The stores it would serve
(Juno, Bleep, Qobuz, Shopify label stores) return 403 or a bot challenge to a script, so
there is nothing to read. TinkerTune does not try to get around a store's bot blocking.

So a page is either **verified** by `storepage` (Bandcamp, including custom domains, and
Beatport when it answers), or it is **unverified**: it can be recorded only with a stated
reason and is flagged to the owner, who confirms it by eye. All grep instructions leave
the skill. Track pages are covered by the structured read, which already parses a track
page's own title, version and ISRC.

### D2 — `link add` verifies the page it records (R32; causes 1, 2, 3)

Before writing a **candidate** page link, `link add` makes one GET with a browser
User-Agent and nothing more, then runs `page_release` and `audit_release` against the
song's `title`, `artistNames`, `isrc` and `durationMs`.

| Verdict | `link add` does |
|---|---|
| `ok` | records it; the verdict is stored on the link |
| `wrong-release` | refuses with exit 8, naming what the page actually sells. Only `--override "<reason>"` records it, on the owner's go-ahead only; the skill forbids agents to use it |
| `dead` (404/410) | refuses with exit 8 |
| `blocked` (401/403/429/503, a challenge page, a network error), `unreadable`, `uncheckable`, `suspect` | refuses with exit 8 unless `--unverified "<what the agent saw on the page>"` is passed |

Links that skip the check:

- A link already recorded, or one rejected on sight (trust 1).
- A direct file link (R30): a `HEAD` request is made and its status is stored, with no
  gate, since the owner decides whether to download it anyway.

`--dry-run` fetches and prints the verdict without writing.

The link entry gains two keys:

- `verification`: `{verdict, detail, checked_at}`
- `unverified_reason`, present only when `--unverified` was used

Neither key is amendable. Both go into `IDENTITY_FIELDS`, because they record what
happened at record time. `validate` checks their shape offline and treats a link without
them as legacy. The design spec's §9.6 note that the Links JSON shape is TuneTracker's
"unchanged" gets an R32 amendment, as `amendments` already did.

Tests never touch the network (§14). The fetcher is a single function that a `conftest`
autouse fixture replaces, returning `blocked` by default. Existing tests that record
links pass `--unverified`.

### D3 — Duration and ISRC as evidence (cause 6)

- `page_release` keeps per-track durations: Bandcamp `trackinfo[].duration` in seconds,
  and Beatport `length_ms`.
  - The Beatport field name is assumed from its API and is **unconfirmed** against a live
    page, because Beatport blocks scripts. When the field is absent there is no duration
    evidence and nothing else changes.
- In `audit_release`:
  - An ISRC hit is still decisive.
  - A title match whose duration is off by more than 3 s becomes `suspect`, with the
    message "same title, different length (radio edit vs extended?)". It is not
    condemned, since which version the owner wants is their call.
  - A title miss by the same artist, with exactly one track within 1 s of `durationMs`
    **whose title is a near-spelling of the song's** (similarity 0.8 or more after
    normalising), becomes `ok`, with "title differs, duration matches" in the detail. This
    retires the "Spirits of The Wild" class of false `suspect`.
  - Length alone never rescues a title (amended 2026-12-07, from review). On a 12-track
    album some other track lands within 1 s of the song about one time in ten, so a
    duration-only rescue would record the wrong song as `ok`.
- The dispatch prompt's TRACK block gains `isrc:`, and says that an ISRC printed on the
  page is decisive.

### D4 — Covered songs are verified too (cause 8)

`--covers-isrcs` is accepted only on a page that verifies `ok`. Each covered ISRC is
resolved to its song and run through the same `audit_release` against the same page.

- Any covered song that isn't `ok` refuses the whole add, naming that song.
- An ISRC that matches no song in the library is refused as well.

An unverified page cannot claim coverage. The controller records it on each song
separately, with `--unverified`, so each song carries its own flag. The skill's bundle
sweep records through `--covers-isrcs` and never by matching titles itself.

### D5 — Per-track artist on compilations (cause 7) — approved by the owner 2026-12-04

When a matched tracklist entry names its own performer, that performer must share a name
with the song's artists, or the verdict is `wrong-release`. The performer comes from:

- Bandcamp `trackinfo[].artist`, set on compilations where it differs from the page artist;
- otherwise, a leading `"Artist - "` in the track title (the shape Bandcamp compilations
  and remixer-account pages use);
- Beatport's per-row `artists`.

When the entry names no performer, the page-level artist rule applies as today. When the
page artist is "Various Artists" or the label, and the entry names no performer either,
the title match needs a duration match (D3) to reach `ok`; otherwise it is `suspect`.

Remixers count as the song's artists, since Spotify lists them in `artistNames`. This
keeps the KILBOURNE-account page for "Saturna - Luna (KILBOURNE Remix)" passing.

### D6 — `link_audit` fixes (cause 10)

- A `blocked` verdict, the same one D2 uses, covers 401/403/429/503, challenge pages and
  network errors. It prints no command. `dead` is kept for 404/410 only.
- Release and price verdicts are reported as two columns. A price failure never hides
  the release result.
- `durationMs` is passed through, so D3 and D5 apply to audits too.

### D7 — Skill text

- Delete the Beatport-from-search-listing exception. A page the agent couldn't read goes
  in its report as a lead and is never recorded.
- "Unsure" means don't record, or `--unverified` with what was seen. It never means a
  confident `--note`.
- "Up to three" sources is a ceiling. Zero is an acceptable answer.
- Remove every grep from §Verification. The controller verifies by reading `link add`'s
  stored verdicts and running `link_audit` over the wave, then lists every `unverified`
  link for the owner.
- Explain `--unverified` and `--override` in the hard rules. `--override` is the owner's
  only.

### D8 — The owner sees the flag

The rendered Sources table (`render.sources_table`) and the Sources dashboard row
(`sources._link_view`) both show "unverified: <reason>" on such a candidate. Order is
unchanged; preference is still expressed by order.

### D9 — How a page is read: API over browser, by default

Today the skill leaves this unstated. Agents fall back on WebFetch, which returns a model's
summary of the page and not the page itself. D9 sets an order, and it is a **default
preference**, not a hard rule. It goes in the skill's Default preferences section, and the
owner's RESEARCH.md can override it (the RESEARCH.md spec defines how).

Default order:

1. **The store's API**, where one exists (for example, the Bandcamp search API).
2. **A raw page fetch with a structured parse.** This is the only route `link add` counts
   as verified (D2).
3. **A browser, used read-only**, for pages that block scripts. A link recorded from what
   the browser showed is recorded with `--unverified`, quoting what was seen.
4. **WebFetch summaries and search-result snippets: leads only, never evidence.** A link
   is never recorded on their word.

The preference controls the order and whether the browser is used at all. It never
changes what counts as verified. Only D2's own fetch verifies a page, whatever RESEARCH.md
says. Rule 4 is a hard rule and stays one.

Open: whether a browser read can count as verified. That would mean handing the page's
embedded data to `link add` as a file, so the same parser judges it. The agent would be
supplying the data, so this stays unverified unless the owner decides otherwise.

## Out of scope

- RESEARCH.md and moving preferences into a defaults section get their own spec.
- Re-verifying the 159 existing candidates. `link_audit` does that on demand, and a
  backfill of `verification` onto old links is not proposed.

## Testing

- `tests/test_storepage.py`: durations, the D3 rules, D5 per-track artists, and `blocked`.
- `tests/test_cli_research.py`: each D2 verdict row, `--dry-run`, `--override`, the D4
  coverage refusals, and that a rejected-on-sight or already-recorded link triggers no fetch.
- `tests/test_skills.py`: the research skill carries `--unverified`, has no `grep -ci`,
  and has no "record it with --price unknown" from a search listing.
- `tests/test_validate.py`: the shapes of the new keys.
