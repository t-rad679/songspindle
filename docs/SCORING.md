# Scoring — the ranking numbers

Lives in `src/songspindle/core/score.py`; tested by `tests/test_score.py`. Every score is a proxy for a play count the
providers never expose. A score is a pure function of the signal snapshots: same inputs, same score.

## Signals and weights (100 points)

| Signal | Weight | Fires when | Capability (declared by) |
|---|---|---|---|
| top tracks | 40 | the track is in the source's top 50 for any range; `40 × (1 − 0.6 × (rank − 1) / 49) × range weight`, max over ranges (short 1.0, medium 0.8, long 0.6) | `top_tracks` (source) |
| artist affinity | 25 | `25 × log1p(library count of the track's best artist) / log1p(max library count)`; max over the track's artists | `artist_affinity` (library) |
| saved | 20 | the track is in the owner's saved tracks | `saved` (source) |
| recently played | 10 | the track is in the 50 most recently played | `recently_played` (source) |
| container recency | 5 | `5 × percentile rank of the song's earliest addedAt across its wanted containers` | `container_recency` (source) |

`score = round(sum)`; `tier`: A ≥ 70, B ≥ 50, C ≥ 30, else D. Queue order: tier, score descending, ISRC ascending.

## Renormalisation and `scoreBasis`

Weights renormalise over the signals the adapters declare: `scale = 100 / sum(weights of available signals)`. A source with only
`container_recency` against a library with `artist_affinity` scores affinity 83.3 and recency 16.7. Every song records
`scoreBasis` = `{provider, signals_available, weight_scale}`; scores with different bases are never compared, by the tool or by the owner.

All four source-declared signals, including `container_recency`, are **opt-in**: a signal counts only when the source
adapter's capabilities explicitly name it. (TuneTracker's reference scorer treated `container_recency` as opt-out —
available unless a provider disabled it. Every adapter today, including the real Spotify adapter, declares it, so this
changes nothing yet; it would matter the day a source adapter is added that cannot supply an `addedAt`.)

## Stability

Signals refresh only on `fetch --signals` (saved tracks are cached seven days); `sync --freeze-scores` reuses the previous
diff's scores; the report lists every score delta.
