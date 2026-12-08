# Fallback — if the Spotify credential dies

The Spotify adapter uses the Spotify Web API directly with a refresh token the owner
already holds — the file named by `credentialFile` on the Spotify `provider` config note
(or `$SONGSPINDLE_SPOTIFY_CREDENTIAL`, checked first). One common source of that file is an
MCP server checkout; any app's refresh token with the same scopes works. If that credential
is revoked, `songspindle fetch --role source` fails with a `ProviderError` (exit 9) naming
the token-refresh failure and pointing here.

## First: is it really dead?

```
python3 - <<'PY'
import json, os, requests
path = os.environ.get("SONGSPINDLE_SPOTIFY_CREDENTIAL") or "<credentialFile from the provider note>"
c = json.load(open(os.path.expanduser(path)))
r = requests.post('https://accounts.spotify.com/api/token',
                  data={'grant_type': 'refresh_token', 'refresh_token': c['refreshToken']},
                  auth=(c['clientId'], c['clientSecret']))
print(r.status_code, r.text[:200])
PY
```

A 200 means the credential is fine and the failure was transient (rate limit, outage) —
rerun. A 400 `invalid_grant` means the refresh token is revoked.

## Repair path (preferred): re-authorize whichever app issued the token

Re-run the authorization flow of whichever app issued the token (for an MCP server
checkout, its README describes it) so it rewrites `refreshToken` in the same file, and
`songspindle` picks it up unchanged — nothing in `credentialFile`'s path or the provider
note needs to change. This is the path to take; the one below is the emergency.

## Emergency path: fetch through the MCP tools

The Spotify MCP tools (`mcp__spotify__getPlaylistTracks`, `getTopTracks`,
`getUsersSavedTracks`, `getRecentlyPlayed`) still work inside an agent session even when
the direct API path does not, because the agent runtime holds its own session. They return
**formatted Markdown prose, not JSON** — no album id, no `added_at`, `M:SS` durations,
**no ISRC**.

To use them you would write a small adapter, `providers/spotify_mcp.py`, whose
`_fetch_container` reads a Markdown dump the agent saved to disk and emits
`CanonicalRecord`s with:

- `isrc=None` for every track → identity degrades to the normalised title+artist match
  (`docs/MATCHING.md`), every affected song loses its one unambiguous identity signal, and
  duplicate-release collapsing is weaker;
- `added_at=None` → the playlist-recency signal is unavailable; declare it absent from
  `AdapterCapabilities.signals` so `docs/SCORING.md`'s weights renormalise over what remains;
- `album=None` (no `provider_album_id`) → album notes become name-based instead of
  id-based, which is a weaker identity than every other provider gets.

Register it as a second `provider` config note (`adapter: spotify_mcp`, `roles: [source]`,
`nouns`/`signals` matching whatever the Markdown dump actually contains) and point the pair's
`~sourceProvider` at it instead. Bindings keyed on ISRC will not resolve until ISRCs return;
normalised-match bindings still will. Expect a one-time wave of `scoreBasis` changes in the
sync report, and **do not** compare its scores with the ISRC-era ones — `scoreBasis` differs
on purpose, and `docs/SCORING.md` forbids comparing across bases.

This path costs an LLM transcription step inside the fetch loop and loses identity strength.
It is documented so a future session does not have to rediscover it; it is **not** the
default and should be dropped as soon as the credential is repaired.
