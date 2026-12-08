# Providers — the adapter contract and how to write the next one

Everything provider-specific lives in `src/songspindle/providers/`. Nothing below the
fetch/compute boundary — `core/diff.py`, `core/match.py`, `core/score.py`, `core/plan.py`,
`core/validate.py` — knows which provider produced a record, or even that providers exist
(`tests/test_independence.py` proves it against the whole package, not just `core/`).

## Two roles, pluggable providers

| Role | Question | Shipped | Config key |
|---|---|---|---|
| `source` | What does the owner love? | Spotify (`adapter: spotify`) | `~sourceProvider` on a pair note |
| `library` | What can the owner perform? | Mixxx (`adapter: mixxx`) | `~libraryProvider` on a pair note |

A provider declares `roles` as a list and may hold both (a future Rekordbox adapter would).
A pair names one container per role. `config/records.py`'s `_pair()` rejects, at load time, a
pair whose provider cannot play its role.

## The canonical record (`providers/interface.py: CanonicalRecord`)

Thirteen fields, always present, `None` when the provider has nothing:

```jsonc
{
  "provider": "spotify",
  "provider_item_id": "5smzwOCtNpDrH9Fn4DaqiZ",
  "isrc": "CA5KR1841691",                           // null when the provider has none
  "title": "Majesty - CloZee Remix",
  "artists": [ { "name": "Apashe", "provider_artist_id": "1fd3…" } ],
  "album": { "name": "…", "provider_album_id": "3t5…", "release_date": "2018-11-29",
             "album_type": "single", "total_tracks": 1, "artists": [ … ], "cover_url": "…" },  // or null
  "duration_ms": 264031,
  "added_at": "2026-08-26T19:20:02Z",
  "position": 1,
  "local_path": null, "filetype": null, "bpm": null, "key": null   // library providers fill these
}
```

`artists[].name` may be a compound string (`A, B feat. C`) — Mixxx stores it that way;
`core/normalize.py` splits it, never the adapter, unless the provider itself hands back
separate artists already.

## The contract (`providers/interface.py: Adapter`, `AdapterCapabilities`, `Snapshot`)

```python
class Adapter(ABC):
    def __init__(self, provider: ProviderConfig, role: str)        # raises UsageError if role not in provider.roles
    def describe(self) -> AdapterCapabilities                       # roles, nouns, signals, writable_membership
    def list_containers(self, noun) -> list[ContainerInfo]          # dispatches to _list_containers after a noun check
    def describe_container(self, noun, container_id) -> ContainerInfo | None
    def fetch_container(self, noun, container_id) -> Snapshot       # dispatches to _fetch_container
    def fetch_signals(self, skip=frozenset()) -> dict[str, list[CanonicalRecord]]   # {} when AdapterCapabilities.signals is empty
    def set_members(self, noun, container_id, track_ids) -> None    # raises NotSupported unless writable_membership
    request_count: int
def load_adapter(provider: ProviderConfig, role: str) -> Adapter
```

`describe().nouns` is the adapter's complete set of container nouns; `list_containers`/
`fetch_container` raise `UsageError` for any noun outside it, before your subclass's
`_list_containers`/`_fetch_container` ever runs. `load_adapter` dispatches on
`ProviderConfig.adapter` (`"spotify"` → `providers/spotify.py`, `"mixxx"` →
`providers/mixxx.py`); an unknown adapter name is a `UsageError` naming the ones it knows.

`Snapshot.meta` is a free-form dict of provider facts about the last `fetch_container`
(Mixxx: `paths_verified`, `paths_missing`, `missing_paths`, `warnings`; Spotify:
`episodes_skipped`, `local_files_skipped`). `providers/fetch.py`'s fetch driver merges it
into the written snapshot's header, namespacing any key that collides with the snapshot
format's own reserved names (`schema`, `source`, `fetched_at`, `record_count`,
`content_hash`) under an `adapter_` prefix rather than letting the whole fetch abort.

Signals: return `{"top-long": [...], "top-medium": [...], "top-short": [...], "saved": [...], "recent": [...]}`
using exactly those five names (`providers/interface.py: SIGNAL_NAMES`); for the three
`top-*` lists set `position` to the 1-based rank. The scorer matches signal records to
playlist tracks by ISRC first, then by `provider_item_id` (`docs/SCORING.md`).

## The Provider configuration note, instead of `providers.yaml`

Everything a `providers.yaml` entry used to hold is now a `provider` config note's own
attributes (`core/values.py`'s `SCHEMA["provider"]`), all owner-zone, written once at
`setup --add-provider`/by hand and never rewritten by `sync`:

| Attribute | Meaning |
|---|---|
| `providerName` | the name every pair/tag-mapping relation and `config/records.py` keys on |
| `adapter` | `spotify` \| `mixxx` — dispatches `load_adapter` |
| `roles` (multi) | which roles this provider can play (`source`, `library`) |
| `nouns` (multi) | container nouns it exposes (`playlist`, `crate`, `library`) |
| `credentialFile` | Spotify only — path to the refresh-token JSON |
| `rateLimitPerMinute` | Spotify only — `None` means "the adapter decides" (its own default, never unlimited) |
| `mixxxlibPath` | Mixxx only — path to the `mixxxlib` executable (default `mixxxlib` on `PATH`) |
| `settingsPath` | Mixxx only — `--settings-path` to pass through, if the owner's Mixxx profile is not the default |
| `libraryRoot` | Mixxx only — where the owner's audio files live, for `songspindle:import` |
| `beetsConfig` | Mixxx only — the owner's beets config, for `songspindle:import` |

`ProviderConfig` (`config/records.py`) is the typed read of this note; `config/load_config`
never raises on a malformed one — a bad optional field (e.g. a non-numeric
`rateLimitPerMinute`) drops that one provider into `LibraryConfig.problems` instead of
crashing every other note's config.

## Rate limiting

`providers/ratelimit.py`'s `TokenBucket(rate_limit_per_minute)` is one bucket per adapter
instance, built from `ProviderConfig.rate_limit_per_minute` (or the adapter's own default —
`DEFAULT_RATE_LIMIT_PER_MINUTE = 30` for Spotify) the first time it is needed, never passed
in from outside. `providers/spotify.py` calls `self.bucket.wait()` before every request; a
429 response honours the server's own `Retry-After` (delta-seconds **or** an HTTP-date —
both are legal per RFC 9110, and a garbled header degrades to the same exponential backoff
used when the header is absent, never a crash) and halves the bucket for the rest of the run.
Every request is counted in `request_count` and surfaces in the fetch report's `requests:`
line. Mixxx has no bucket — `rate_limit_per_minute` is `None` there (a local subprocess call,
not a paced network request).

## The `mixxxlib` subprocess — the whole of the Mixxx adapter's I/O

SongSpindle never opens `mixxxdb.sqlite`. Every read of the Mixxx library goes through the
`mixxxlib` executable named by the provider note's `mixxxlibPath`:

- **Commands used:** `mixxxlib info --json`, `mixxxlib crate list --json`,
  `mixxxlib crate show <id> --id --tracks --json`, `mixxxlib track list --json`. (`--settings-path <path>`
  is prepended when the provider note sets `settingsPath`.)
- **Exit-code relay** (`providers/mixxx.py: EXIT_NAMES`): a non-zero exit becomes a
  `ProviderError` naming the exit code and, where `mixxxlib` printed a JSON error envelope on
  stderr, its own `error.message` — exit 5 (`mixxx_running`) gets its own friendlier wording
  ("close Mixxx and retry"), since that is the one failure an owner can act on immediately.
- **Envelope trust boundary:** `mixxxlib` is still being built, so a malformed envelope is the
  likeliest failure any caller will see from it. Every envelope is parsed and shape-checked
  before anything touches it — not JSON, JSON that is not an object, a `data` field of the
  wrong type for the command, a missing `ok`/`data` key — each one raises a named
  `ProviderError` (exit 9) with the offending payload truncated into the message, never a raw
  `AttributeError`/`KeyError`/`TypeError` reaching the owner's terminal.
- **`MIXXXLIB_FAKE_DIR` for tests:** `tests/bin/mixxxlib` is a stub executable (Python
  shebang, the one script in this repo that is not zsh, by the plan's own exception) that
  replays committed fixture envelopes by argv instead of touching a real Mixxx install;
  `MIXXXLIB_FAKE_DIR` points it at the fixture directory to read from, and
  `MIXXXLIB_FAKE_EXIT`/`MIXXXLIB_FAKE_LOG` force an exit code or log every invocation, for
  tests that need either.
- A live filesystem check (`os.path.exists`) decides `paths_verified`/`paths_missing` per
  track; when *every* track in a container comes back missing, that is reported as the
  `library_root_unavailable` warning rather than folded silently into the count — an unmounted
  drive and a genuinely emptied library look identical to a live check, and only a human (or
  `core/sync.py`'s refusal) should decide which this is.

## Writing a third adapter — checklist

1. Add a `provider` config note with `roles`, `adapter: <name>`, `nouns`, and whatever
   settings the new adapter needs (follow the Mixxx row's shape above if it is a local
   subprocess, the Spotify row's if it is a paced network API).
2. Create `providers/<name>.py` with a class deriving `Adapter` and a module-level
   `create(provider, role) -> Adapter`; register it in `load_adapter`'s dispatch.
3. Declare `nouns`/`signals`/`writable_membership` on `AdapterCapabilities` honestly — an
   empty `signals` set is fine; `fetch --signals` for a source adapter that declares none is a
   `UsageError`, not a silent no-op.
4. Map the provider's items to `CanonicalRecord`s. Keep the provider's quirks *inside* this
   file (retired endpoints, payload keys, stale flags, duplicate rows) — nothing below the
   fetch/compute boundary may branch on a provider name (`tests/test_independence.py`).
5. Verify paths on disk yourself if this is a library provider; never trust a "deleted" flag
   the provider's own database might carry.
6. Write `tests/test_<name>.py` from a fixture; the deterministic core is never tested
   against a live API (§14) — `tests/conformance/test_trilium_live.py` is the one test file
   that is the exception, and only when `SONGSPINDLE_TEST_ETAPI_URL` is set.
7. Run `songspindle fetch --role <role>` twice: the second run must print `unchanged`.

The container noun is whatever the provider calls it (`playlist`, `crate`, `library`, …).
Two providers sharing a noun collide nowhere: containers are always keyed by `providerRole`
in `core/`, never by noun, and every query that means "a library container" filters on role,
never on `type`.

## Mixxx

Mixxx exposes three nouns: `crate` (reads `crates`/`crate_tracks` through `mixxxlib crate
list`/`crate show`), `playlist` (not yet implemented — `mixxxlib` has no playlist commands
yet, and the adapter raises `ProviderError` saying so rather than silently returning nothing),
and `library` (the whole collection, through `mixxxlib track list`, no container id needed —
`WHOLE_LIBRARY = "*"`). A pair's `libraryNoun` picks one.
