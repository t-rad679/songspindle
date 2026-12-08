> Verbatim from TuneTracker. Module paths are now src/songspindle/core/normalize.py and core/match.py; the Filenames section does not apply on Trilium.

# Matching — the normalization algorithm, verbatim

Lives in `bin/lib/normalize.py` and `bin/lib/match.py`. Tested by `tests/test_normalize.py` and `tests/test_match.py`, which encode the four traps below. **Do not change one without the other.** This is code, never LLM judgement: two runs a week apart must agree about whether the owner already owns a track (DESIGN.md §13.2).

## Normalization

```
normalize_artists(s) -> frozenset[str]:
    1. NFKD, drop combining characters          Clozée → Clozee
    2. ’ → '
    3. lowercase
    4. replace  feat. | ft. | featuring  with ","
    5. split on  ,  &  /  " x "  " and "
    6. strip each part to [a-z0-9] only
    7. drop empties; return as a set

normalize_title(s, artists) -> str:
    1. NFKD, drop combining characters
    2. ’ → '
    3. lowercase
    4. strip a leading "<artist> - " prefix if the prefix normalizes to a subset of `artists`
    5. remove "(feat …)" and bare "feat …"
    6. "&" → "and"
    7. remove the phrase "original mix"
    8. strip to [a-z0-9] only

norm_key = "|".join(sorted(artist_set)) + "::" + norm_title
```

## The match rule

> **A match requires identical normalized titles AND a non-empty artist-set intersection.** Both conditions. Never one.

Intersection, not equality of artist sets, because providers disagree on who is an artist: Spotify credits the remixer (`CloZee, LSDREAM — ALTR`), local tags usually do not (`CloZee — ALTR`). On the real data this is the difference between 47 and 1 library-only tracks.

`norm_key` is still recorded on every song note and in `bindings.yaml` — it is the stable *key* for a recording on the library side — but the fresh-match step compares title and artists separately.

## The four traps (the test suite)

| # | Trap | Fixture | Must produce |
|---|---|---|---|
| 1 | Remix notation | `Aperture (Seeker Remix)` vs `Aperture - Seeker Remix` | identical norm_title `apertureseekerremix` |
| 2 | Artist inside title field | `Akasha Rec, 41x - Frequency` | prefix stripped → `frequency` |
| 3 | `feat.` on different sides | artist `X feat. MOONZz` / title `Hold On (Feat. MOONZz)` | match |
| 3b | `feat.` credit NOT at end of string (remix after it) | title `Hold On (feat. MOONZz) - Skysia Remix` | `holdonskysiaremix`, i.e. does **not** collapse onto the bare original's `holdon` |
| 4 | Multiple releases, same track | Kailasa / 1234 / Rocketship - Skysia Remix | one logical track, all ids recorded |

Trap 4 is handled by ISRC on the source side (§7.1: playlist items are grouped by ISRC before matching; every id observed is kept under `external_ids.<provider>.tracks`) and by dedup-on-`norm_key` on the library side (the `Places Long Forgotten` rows 783/817/981 collapse into one recording; `Dimension Hopping` and `Dimension Hopping (Original Mix)` likewise).

## Dedup versus disambiguation

Rows with *identical* artist and title are one recording with several library rows — **deduplicated**. Remixes are named as such by the artist and the label — **disambiguated by title alone**. The six `Places Long Forgotten` rows yield four song notes. No filename ever carries an id.

## Diffing

```
source_tracks   = collapse by ISRC (fallback norm_key)          # LogicalTrack
library_groups  = group by norm_key                              # LibraryGroup

for each source track, first match wins (§7.3):
    1. rejected_matches  — those library ids are never proposed again
    2. manual_overrides  — the owner's explicit binding
    3. existing bindings — still-present library ids from a previous run (keyed on ISRC, so a retag cannot break it)
    4. fresh match       — same norm_title AND shared artist, minus rejected ids  → recorded as an auto binding
    5. unmatched         → source_only

library groups nobody claimed → library_only
exclude: true (from a song note) removes a recording from both directions
```

## Near misses

Same normalized title, **no** shared artist. Never auto-resolved; listed in `diff.json` and in the sync report under *Near misses (human adjudication)*. The owner resolves one by typing `manual_match: <library id>` into the song note (promoted to `bindings.yaml` on the next sync) or by adding a `rejected_matches` entry. A row a `notMatch` binding rejects for that track is a near miss someone already checked: it is left out of the list, and a pair whose every row is rejected is not reported again.

## Filenames (cosmetic, never identity)

`songs/<first individual artist> - <display title>.md`, where `display_title` rewrites only a trailing ` - <words> (Remix|Mix|Edit|VIP|Bootleg|Flip|Rework|Dub)` into parentheses so both providers yield the same name. `title` in frontmatter keeps the provider's exact string. Collisions between *different* recordings climb the ladder `(year)` → `(year, 2)`, recorded once in `state/notes-index.json` and never moved.
