# Store page fixtures

Bandcamp pages saved verbatim on 2026-12-09 with `songspindle.pagefetch.get` (the system
curl path), for the page-check bugs found in the 2026-12-08 research run. Every one of them
sells the queued recording; `audit_release` should not refuse any of them.

| File | Issue | Queue song | What should happen |
|---|---|---|---|
| `sagradose-yarnana-track.html` | #1 | "Yarnana - Remix", `isrc:QZWDE2680639`, 213000 ms | The page's own ISRC matches, so `ok` |
| `highvibe-dreamdancer-track.html` | #2 | "Dreamdancer - Blooming Temple Mix", `isrc:GBWUL2684598`, 300583 ms | "Mix" and "Remix" by the same remixer are the same version, so `ok` |
| `highvibe-dreamdancer-album.html` | #2, #4 | as above | `ok`; the parse currently returns 38 tracks for a 19-track album (#4) |
| `jumpsuit-lily-moon-track.html` | #2 | "Lily Moon - Isaac Chambers Remix", `isrc:UKACT1615471`, 398173 ms | "ft. Jarrod Brereton" inside the brackets is a credit, not a different version, so `ok` |
| `jumpsuit-tide-remixes-album.html` | #2 | as above | `ok` |
| `fantasticfungi-reimagine-vol-ii-album.html` | #3 | "One Giant Consciousness - Fantastic Fungi: Reimagine" by Desert Dwellers, `isrc:USWS42021113`, 280000 ms | Various Artists compilation; track 1 is the recording, so `ok` |

Titles, ISRCs and durations are from the queue as recorded in the research run and the
issues. Artists other than Desert Dwellers were not written down; read them from the page
or from `songspindle link list <identity>`.

## Pages without `data-tralbum` (#10)

Some Bandcamp pages (newer layout, 2026-12) no longer embed `data-tralbum`. No such page was
at hand when these were saved, so two are constructed: the saved page above with its
`data-tralbum` attribute removed and nothing else changed. Each comes with the real
`tralbum_details` answer for the same ids, saved on 2026-12-09 from
`https://bandcamp.com/api/mobile/25/tralbum_details?band_id=…&tralbum_id=…&tralbum_type=a|t`.

| File | From | API ids |
|---|---|---|
| `sagradose-yarnana-track-no-tralbum.html` + `sagradose-yarnana-track-tralbum-details.json` | `sagradose-yarnana-track.html` | band 3503735445, track 1348488348 |
| `fantasticfungi-reimagine-vol-ii-album-no-tralbum.html` + `fantasticfungi-reimagine-vol-ii-album-tralbum-details.json` | `fantasticfungi-reimagine-vol-ii-album.html` | band 1854804, album 2727392738 |
