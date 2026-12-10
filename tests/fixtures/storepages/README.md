# Store page fixtures

Bandcamp pages saved verbatim on 2026-12-09 with `songspindle.pagefetch.get` (the system
curl path), for the page-check bugs found in the 2026-12-08 research run. Every one of them
sells the queued recording; `audit_release` should not refuse any of them. The #5 rows are
price-audit cases: the recorded price is right and `audit_price` should agree.

| File | Issue | Queue song | What should happen |
|---|---|---|---|
| `sagradose-yarnana-track.html` | #1 | "Yarnana - Remix", `isrc:QZWDE2680639`, 213000 ms | The page's own ISRC matches, so `ok` |
| `highvibe-dreamdancer-track.html` | #2 | "Dreamdancer - Blooming Temple Mix", `isrc:GBWUL2684598`, 300583 ms | "Mix" and "Remix" by the same remixer are the same version, so `ok` |
| `highvibe-dreamdancer-album.html` | #2, #4 | as above | `ok`; the parse currently returns 38 tracks for a 19-track album (#4) |
| `jumpsuit-lily-moon-track.html` | #2 | "Lily Moon - Isaac Chambers Remix", `isrc:UKACT1615471`, 398173 ms | "ft. Jarrod Brereton" inside the brackets is a credit, not a different version, so `ok` |
| `jumpsuit-tide-remixes-album.html` | #2 | as above | `ok` |
| `fantasticfungi-reimagine-vol-ii-album.html` | #3 | "One Giant Consciousness - Fantastic Fungi: Reimagine" by Desert Dwellers, `isrc:USWS42021113`, 280000 ms | Various Artists compilation; track 1 is the recording, so `ok` |
| `davidstarfire-do-u-track.html` | #5 | "Do U?", `isrc:CA5KR2529465`, recorded free | Free download (`download_pref` = `FREE`) with `minimum_price` 1.5; `page_prices` reads 0, so free is `ok` |
| `davidstarfire-ultraterrestrial-bass-temple-remix-track.html` | #5 | "Ultraterrestrial (Bass Temple Remix)", `isrc:CA5KR2504846`, recorded free | As above, with an email required; still free |
| `hyperlight-so-high-track.html` | #5 | "So High", `isrc:QZWDE2509148`, recorded $2 | `is_set_price` is `1`; fixed $2 over a 1.5 floor, so $2 is `ok` |
| `liquidbloom-resonant-migration-atyya-track.html` | #5 | "Resonant Migration (ReGen: ATYYA Remix)", `isrc:QMBE21703203`, recorded $2 | As above: fixed $2 |
| `liquidbloom-regen-atyya-remixes-album.html` | #5 | as above, album link, recorded $9 | Fixed $9 over a $6 floor, so $9 is `ok` |

Titles, ISRCs and durations are from the queue as recorded in the research run and the
issues. Artists other than Desert Dwellers were not written down; read them from the page
or from `songspindle link list <identity>`.
