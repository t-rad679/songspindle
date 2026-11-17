---
name: research
description: Find legitimate download sources for the highest-priority tracks the owner loves but cannot yet play, rate each source for trust and quality, prefer album/EP releases that clear several queued tracks at once, and record everything on the song notes. Fans the per-track searching out to a wave of subagents on the controller's own model, each finding up to three sources per track, and verifies what they report. Use when the owner asks to research sources, work the queue, or find where to buy tracks. The only TinkerTune skill that exercises judgement. Downloads nothing unless the owner says yes to a direct file link it found.
---

# tinkertune:research

Works the acquisition queue of the library. You find and assess sources; `tinkertune`
records them. The owner buys. Nothing here downloads audio, except a direct file link the
owner has asked you to fetch (§Direct file links).

**You are the controller.** You do not search for tracks yourself — you dispatch a wave of
subagents on your own model, one per track, and then verify what they bring back (§Fan-out). Searching
a track by hand is the exception: a single leftover track, or a track a wave already failed.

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

## Hard rules (the link rules are enforced by `tinkertune link add`/`restore`; break none of them by editing a Links note by hand)

1. **Never re-propose a rejected source.** Read a song's existing links — including rejected
   ones — before searching. Do not add a rejected URL again, and do not add another page on
   the same domain for the same track unless it is a genuinely different release.
   `link add` of a URL already recorded as rejected is refused (exit 8, naming `link restore`);
   re-adding is not a workaround. If you believe a link was rejected **in error** — including
   any rejected for its format before R29 retired that rule — REPORT it to the owner with the
   URL and why. `tinkertune link restore NOTE --url … --reason …` runs only on the owner's
   go-ahead, with the owner's reason; if you run it on that go-ahead, pass `--actor agent`.
   `tools/restorable_links.py` lists every link a live hard rule no longer rejects.
2. **Check for an album/EP/compilation first** and prefer it when it covers more of the queue
   at comparable cost. Record **both** the release page and the track page when both exist;
   preference is expressed by order and `--note`, never by withholding an option. Never prefer
   a release that is mostly unwanted: a 12-track album covering one queued track at a higher
   total cost than the single loses.
3. **Record `--price`, `--formats`, and `--release-scope` on every link.** Unknown price is
   `"unknown"`, not blank.
4. **Do not download anything on your own initiative** — not audio, not previews, not "to
   check the format." Read the page. Fetching a page's HTML with `curl`/WebFetch is reading
   it; fetching anything that *is* audio is not. The one exception is a direct file link the
   owner has said yes to (§Direct file links).
5. **Never set `status` by hand.** `tinkertune link add` advances `missing → sourced` itself
   when it appends a candidate. Nothing else moves status in this skill, except an owner-authorised `link restore`, which
   can take a `missing` song to `sourced` (with `--actor agent`), and the `acquired`
   transition for a direct file link the owner said yes to (§Direct file links).
6. **Never invent a URL.** A plausible slug is not a source. Every recorded link is one whose
   page was actually read. Slug-guessing against an artist's Bandcamp wastes a wave on 404s.

## Procedure

1. `tinkertune status --bundles` — bundles first: one release that clears several queued
   tracks is the best use of the owner's next ten minutes.
2. `tinkertune queue --limit <wave size> --json [--tier A]` — selects tracks with
   `status == missing`, not excluded, due for a recheck, ordered tier → score → ISRC, and
   leases the batch for one hour so a concurrent session will not duplicate the work. Set
   `TINKERTUNE_HOLDER` to a stable name if resuming a lease later matters.
3. **Dispatch a wave** of researchers, one per track — see §Fan-out for the model, the wave
   size and the prompt. Record nothing yourself yet.
4. **Verify every reported link before trusting it** (§Verification). A subagent's report is
   model output, not evidence.
5. **Sweep the bundles the wave surfaced.** For each album/compilation any agent found, pull
   its tracklist and check every title against the queue — a comp that was found for one track
   routinely carries two or three more. This is the single highest-yield step in the skill and
   no per-track agent can do it, because none of them can see the whole queue.
6. `tinkertune queue --release` when the batch is done (leases also expire on their own after
   an hour).
7. **Re-render the notes — run the sync yourself, do not just suggest it.**
   `tinkertune sync --dry-run` then `tinkertune sync`. `link add` writes the links list but
   only `sync` rebuilds the rendered Sources section inside each note, so until this runs the
   dashboard and the note's own content lag behind what was just recorded.
   - Do it **after** step 6, so no lease is held while notes are rewritten, and never
     alongside a `fetch`.
   - Skip it only if no links were recorded at all; say so if skipped.
   - Expect UPDATEs confined to the notes just touched. A CREATE, or anything on a note not
     part of this batch, means something changed that was not done here — report it.
8. Report to the owner per track: what was found, the recommended link, price, formats, and
   any doubt about version identity. Mention the sync that was run: notes updated, and any
   status that advanced to `sourced`. Say which wave size and model you used, so the owner can
   compare runs. If the wave turned up any direct file links, list them here and ask about
   them (§Direct file links).

## Fan-out

**Model: the same as yourself, named explicitly** (the owner's call, 2026-11-16). Pass your
own model as `model` rather than omitting it, since an omitted `model` may fall back to a
configured default subagent model. Dispatch all agents of a wave in **one message** so they run concurrently.

**Wave size: start at 5.** One track per agent, never two agents on one track. The knobs the
owner may want varied between runs:

| Knob | Default | Why vary it |
|---|---|---|
| Wave size | 5 | Bigger waves finish sooner but spend tokens on tracks a bundle would have cleared for free — step 5 can make later tracks moot. |
| Model | Same as the controller | Only if the owner asks to trial a cheaper one; say which in the report. |
| Sources per track | 3 | Fewer finishes sooner; more rarely finds anything the first three did not. |
| Tracks per agent | 1 | 2–3 same-label tracks in one agent shares its page reads and its bundle reasoning, at the cost of durability if it stalls. |

Agents **write** (`link add` is theirs to run) but never `sync`, `fetch`, `crates apply`, or
`transition`. Keeping `link add` with the agent is what makes a wave durable: a stalled agent
loses only its own track, and the ones that finished are already recorded.

### The dispatch prompt

Copy this verbatim. Substitute only `<SKILL_DIR>` (the base directory shown to you when this
skill loaded) and the `TRACK` block, which you fill from the queue JSON. Everything else is
the same for every agent in every wave.

```
You are researching ONE track for a DJ library's acquisition queue. Find up to THREE
legitimate sources the owner can buy or free-download it from, assess each, and record each.
You never buy anything and you never download audio.

Read <SKILL_DIR>/SKILL.md first — its "Hard rules" section is authoritative and binds you.
The rules that most often get broken, restated so you are safe even if that read fails:
  - If you find a direct file URL (.mp3/.wav/.aiff/.flac/.zip), record it with `link add`
    like any page, but do not download it. Also list it in your report under DIRECT
    FILES; the controller asks the owner whether to fetch it.
  - NEVER invent or guess a URL. Only record a page you actually read. Guessed Bandcamp
    slugs 404 — do not spend turns on them.
  - Never download audio or previews. Reading page HTML is fine.
  - Do not re-propose a URL already recorded as rejected for this track.
  - `tinkertune link add` is the ONLY command you may run that writes (never `link restore`; report a wrongly rejected link to the owner instead). Never run sync,
    fetch, crates apply, or transition. Never set status by hand - link add advances
    missing -> sourced itself.
  - If a tinkertune command exits 5, the library is locked: report it and stop. Never
    unlock --force.

TRACK
  identity:   <songIdentity, e.g. isrc:QZZEB2420593>
  artist:     <artist>
  title:      <title>
  album:      <albumName from the queue JSON, or unknown>
  label:      <label, if the queue JSON has one, else unknown>
  durationMs: <durationMs>
  released:   <releaseDate>
  existing links (do not re-propose): <rejected URLs and domains, or "none">

HOW TO SEARCH, in this order. Do not stop at the first verified source: keep going down
the list until you have recorded THREE verified links for this track, or have worked
through every step. Every link you record counts toward the three, a release page and a
track page included. Three different stores are worth more to the owner than three pages
on one, so once a store has given you a link, look elsewhere before taking a second from it.

1. Bandcamp's JSON search API. Do this FIRST - it indexes all of Bandcamp, including
   compilation placements that an artist's own page does not list, and it needs no browser
   (bandcamp.com/search is JS-only and will return a loading stub):

     curl -sS -X POST \
       https://bandcamp.com/api/bcsearch_public_api/1/autocomplete_elastic \
       -H 'Content-Type: application/json' \
       -d '{"search_text":"<artist> <title>","search_filter":"","full_page":false,"fan_id":null}'

   Results are in .auto.results[]: `type` ("b" band, "a" album, "t" track), `name`,
   `band_name`, `album_name`, and `item_url_path` (the full URL - use it, never build one).
   Try several phrasings: "artist title", the title alone, the label name, a featured
   artist's name. ZERO hits across several phrasings is strong evidence the track is not on
   Bandcamp at all - much stronger than a failed web search - so say so and move on.
2. The artist's and the label's own Bandcamp `/music` page, for a release the API ranked low.
3. Beatport / Juno / Bleep. Beatport returns HTTP 403 to automated fetches; if you can only
   see its search listing, record it with --price unknown, a conservative --quality 4, and
   say in --note exactly what you could not verify.
4. A label store, then a free-download gate (Hypeddit/Toneten), then SoundCloud free DL.
   A SoundCloud page's embedded `purchase_url` often points straight at the real store page.

Source preference: Bandcamp free/NYP -> artist free-download gate -> label compilation ->
Bandcamp paid -> label store -> Beatport/Juno -> SoundCloud free DL.

READING A BANDCAMP PAGE WITHOUT A BROWSER. Fetch it with a normal browser User-Agent; the
page embeds a JSON blob in the `data-tralbum` attribute. HTML-unescape it and parse:
  - current.minimum_price + current.currency -> the price ("$N or more" when name-your-price)
  - trackinfo[].duration -> SECONDS as a float
  - trackinfo[].title, album_release_date, and the <title> tag -> artist/title/label
Bandcamp offers AIFF, WAV, FLAC and MP3 320 on every paid digital release, so a Bandcamp
page is `--formats aiff,wav,mp3,flac` and `--quality 5`.

`--quality` is a judgement, not a format lookup — it carries bitrate and mastering too.
As a floor:

| quality | when |
|---|---|
| 5 | lossless offered — AIFF, WAV, FLAC, ALAC |
| 4 | MP3 320 or the best lossy on offer, no lossless |
| 3 | MP3 256 or bitrate unstated |
| 2 | only a lossy format that needs transcoding to play (AAC, OGG, Opus), or an evident transcode |
| 1 | a stream rip |

FLAC counts as lossless because import converts it to AIFF (R29). A store offering
`mp3,flac` is a 5, not a 4.

CONFIRM IT IS THE SAME RECORDING. DJ queues are full of remix/original and VIP/edit
collisions. The decisive check is duration: compare the page's duration in seconds against
this track's durationMs. An exact match (180.857s vs 180857ms) is definitive - say so in
--note. Release dates may differ by a day across regions; that alone is not a mismatch. If
you remain unsure, record the link anyway and state the doubt plainly in --note.
Beware same-name artists: more than one Bandcamp account can carry an artist's name while
belonging to an entirely different musician. Check that the account's other releases fit
before trusting it.

CONFIRM IT IS THE CORRECT RELEASE. The duration check proves you found *a* recording of the
track. This one proves the page you are about to record is a page that actually sells it. A
store search for a remixer's name happily returns a different release the same remixer worked
on, and that page looks entirely plausible - right artist, right label-ish, right format. So,
from the page you actually read:
  - Find THIS TRACK'S TITLE in the page's own tracklist. If it is not there, the page is
    wrong no matter how well the artists line up. This is the decisive check, and it is the
    one that catches a page for a different release by the same people.
  - Read the release title, the label and the catalogue number AS PRINTED on the page, and
    compare them with the TRACK block's album and label. A difference is not automatically
    wrong - a single page, a compilation, or a regional edition all differ legitimately - but
    an unexplained one means keep looking rather than record.
  - Put that evidence in --note in a form you could not have written WITHOUT opening the page:
    the release title as printed, the label and catalogue number, and the track's position in
    the tracklist. "track 4 of 8 on Headway (Remixes), Qualia QEP00010" is evidence.
    "Store page for the <label> release" is not - it is a sentence that is true of every page
    on that store, and it is what a page nobody opened looks like.
  - NEVER reuse a --note across two URLs. If one sentence fits two pages, it describes
    neither. Each note describes the one page you read.
  - THE WORDS IN A URL ARE NOT EVIDENCE. This was learned the hard way, after the opposite
    was written here. A store serves its page by the numeric id and ignores the slug
    completely: `beatport.com/release/vital-signs-remixed/4187062` renders "Bass Mode Pop
    Punk" by Dj Nastypants, and `.../release/lszee-remixes/4984576` renders "Via d'uscita"
    by Wave Mc. The slug is text nobody validates - including you, when you assembled it -
    so a URL that reads exactly right tells you nothing at all. Twelve of the owner's links
    were wrong this way and every one of them looked corroborated.
    So: whenever a URL carries a numeric id - `/p/3830140`, `/release/<slug>/4187062`,
    `/track/<slug>/19799400` - the tracklist check above is mandatory, and the slug counts
    for nothing when you decide whether you have checked it.

CHECK FOR A RELEASE FIRST. If the track sits on an album/EP/compilation, read that page too
and record BOTH it and the track page - preference is expressed by order and --note, never
by withholding one. Never prefer a release that is mostly unwanted: a 12-track album at
$13 that clears one queued track loses to the $1 single. Report the release's full
tracklist in your final answer even if you prefer the single; the controller checks it
against the rest of the queue.

RATE IT. Two independent numbers, never blended:
  trust   5 artist/label official | 4 Beatport/Juno/Bleep | 3 known aggregator
          | 2 unverified third party | 1 likely scam
  quality per the table above — 5 lossless (incl. FLAC) | 4 320 MP3 | 3 256/unstated
          | 2 AAC/OGG/Opus or transcode | 1 stream rip

RECORD IT:
  tinkertune link add <identity> \
    --url "<the exact URL you read>" \
    --release-scope track|album --release-title "<Release>" --source-type bandcamp \
    --trust 5 --quality 5 --formats aiff,wav,mp3,flac \
    --price "$1.50 USD or more (name-your-price)" \
    --note "<why this source, the identity evidence, and any doubt>" \
    --found-at "<how you found it>"
Add --covers-isrcs ISRC1,ISRC2 on a release page that clears more than one queued track.
Use --dry-run first if anything is doubtful.

IF NOTHING LEGITIMATE EXISTS: leave the track `missing`. Do NOT transition it to
`unavailable` - that is the owner's call. Record the best rejected evidence if there is any
(a scam page with --trust 1) so the dead end is remembered.

REPORT BACK: for the track - found or not; the URL(s) recorded; price; formats; trust and
quality with one line of reasoning; the identity evidence (the duration comparison); any
release tracklist you saw; any DIRECT FILES (URL, format, and what page it was on); and
every dead end you ruled out, with the reason. Be explicit
about anything you could not verify. Do not dispatch subagents of your own.
```

## Verification

A subagent's report is model output, not evidence, and it carries no authority. Before the
sweep in step 5, check every URL a wave recorded — it costs one request each:

```
curl -sS -o /tmp/p.html -w 'HTTP %{http_code} final=%{url_effective}\n' -L \
  -A 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36' '<url>'
grep -ciF '<the queued track title>' /tmp/p.html      # 0 means this page does not sell it
grep -o '<title>[^<]*</title>' /tmp/p.html
grep -o 'minimum_price[^,]*' /tmp/p.html
```

Confirm four things: the page returns 200; **the queued track's title appears on it in the
correct place**; the recorded `--release-title` is the release the page actually offers;
and the price matches what was recorded.

**The first grep is the one that decides**, and the `<title>` is the weakest of the four. On a
JavaScript store there may not be a usable title at all — every Beatport page returns
`<title>Play</title>` — while the tracklist still greps cleanly, because the data the page
renders from is embedded in it. Measured against the owner's 16 Beatport links, the title check
was useless on all 16 and the tracklist grep separated the 4 correct links from the 12 wrong
ones with no ambiguity. A track page has no tracklist; there, grep for the artist instead.

`.venv/bin/python tools/link_audit.py --library <id>` does all of this in bulk, and is worth
running over a wave before the greps rather than after. It fetches each page once and asks it
both questions — is this the release the link claims, and is the price right — then prints the
`link amend` or `link reject` command for each finding. It reads Bandcamp and Beatport only;
other stores come back `unreadable`, which is the tool's own limit and not a verdict about them,
and those still need the greps.

Read its three loud verdicts differently, because their false-positive rates are nothing alike:

- `wrong-release` — the page is by a different artist, or sells a different version of the same
  track. Fourteen of these in the owner's library and every one was real. Reject.
- `suspect-release` — the title is not on the page but the artist matches. **Usually innocent:**
  all five in the owner's library were good links whose store spelled the title differently
  ("Spirits of The Wild" for "Spirit of the Wild", "No Picture (Single)" for "No Picture",
  "Depths w/ Peace Sine" for "Depths"). The tool prints no command for these on purpose. Open
  the page and decide.
- `mismatch` / `currency` — the page is right and what was recorded about it is not. Amend.

**Which failure you have decides which command fixes it**, and they are not interchangeable:

- The page is *wrong* — a dead URL, or a different release than the link claims. `tinkertune
  link reject <identity> --url … --reason …`, and the track goes back in the queue.
- The page is *right* but something recorded about it is wrong — a misread price, a format
  list, a `--release-title` copied from the search results, a note asserting more than the
  page says. `tinkertune link amend <identity> --url … --price … --reason …`. The old value
  and the reason are both kept in the entry, `status` never moves, and the correct page stays
  recorded. Before this command existed the only way to change a price was to reject a page
  that was perfectly good, so prices quietly stayed wrong: four in the owner's library had a
  dropped leading digit ($14.99 recorded as $4.99), which skewed the dashboard's cost-per-
  track ranking by up to 11×. Check the digits, not just the cents.

`link amend` is the controller's, not a subagent's — a wave still writes with `link add` only.

This is not a formality. A wave has reported a page on a domain the controller had already
eliminated by hand, and it was real; the inverse happens too. Worse, and the reason the
release check exists: on one store with opaque numeric URLs, two of the three links a wave
recorded were pages for completely unrelated releases that merely shared a remixer's name —
one was a different label's single, one a different artist's record entirely. Both carried a
confident `--note` asserting a release and a label that were not on the page. All three links
on that store shared the *same* note sentence, which is what gave them away: **a note that
would fit several pages is a note written from the search results, not from the page.** Grep
the recorded notes for duplicates across different URLs before trusting a batch.

**A redirect loop is not a dead page.** A label on a custom domain can 301/303 ping-pong with
its `*.bandcamp.com` origin. Try the request from the other side (the custom domain if the
agent tried bandcamp.com, or the reverse); it often resolves once. Read the payload when it
does and record the price and duration from that read, with the loop noted in `--note` and
the alternate URL for the owner to try.

## The per-track method, for when you do it yourself

A leftover track, or one a wave failed, follows exactly the dispatch prompt above: existing
links first, then the Bandcamp JSON API, then artist/label pages, then the stores; confirm the
recording by duration; rate trust and quality separately; record both the release and the
track page when both exist; and if nothing legitimate exists, leave it `missing` and tell the
owner it may belong in `unavailable` — that transition needs their own `--status-note` and a
`--recheck-after` date:
`tinkertune transition <songIdentity> unavailable --actor agent --status-note "…" --recheck-after YYYY-MM-DD`.

## Direct file links

Sometimes a search turns up a link straight to an audio file or archive (`.mp3`, `.wav`,
`.aiff`, `.flac`, `.zip`) rather than a page: a free download an artist posted, a label's
promo zip. Record them with `link add` like any other source; the link is stored with
`link_kind` "file", and it moves the song to `sourced` as a page would. Rate trust by who
posted the file: an artist's or label's own download is as good as their store page, an
unknown file host is not. Put the page you found it on in `--found-at`.

Verifying one is a little different, since there is no page to grep: send a `HEAD`
request (`curl -sIL`) and check that it answers 200 with an audio or zip content type, and
grep the page it was found on for the track's title. Do not fetch the body.

In the end-of-wave report, list each file link with its URL, format, size if known, and
the page it was found on, and ask the owner whether they would like you to download it and
import it.

If they say yes, for each file they named:

1. Move the song to `acquired` on the owner's behalf. It is their edge, and their yes is the
   go-ahead: `tinkertune transition <songIdentity> acquired --actor owner`.
2. Download the file into a new, empty directory under the scratchpad. Unzip an archive
   there, too. Do not open or run anything from it.
3. Check that it is audio of the track you expected: compare the duration with the queued
   track's, as in identity checking above. If it is not, stop and tell the owner.
4. Hand off to `tinkertune:import` with that directory. Import does the matching, the
   owner's confirmation, the beets import and the move to `imported`.

If they say no, or do not answer, leave the files alone.

## Things to say, things not to say

- Scores are proxies for a play count the source provider does not expose — "high-signal,"
  never "most played."
- A `sourced` track is the owner's decision to make (`sourced → acquired` is owner-only). Do
  not urge; present options with prices.
- Report a wave honestly: which tracks the wave failed on, and what the verification
  pass caught. That is how the owner tunes the knobs.
