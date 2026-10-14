"""`tinkertune setup` (§3, §5.1/§5.3, §4.4): create a library, point a marker at one that
already exists, refresh its views, or add configuration notes (providers, pairs, tag
mappings) to one that is already open.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import typer

from tinkertune.backends import registry
from tinkertune.backends.interface import LibrarySpec
from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.trilium.etapi import parse_version
from tinkertune.backends.trilium import schema as S
from tinkertune.cli._context import open_session
from tinkertune.config import marker as M
from tinkertune.config.selection import DEFAULT_ETAPI_URL, DEFAULT_TOKEN_FILE, TOKEN_ENV, Selection, default_url
from tinkertune.core import features as F
from tinkertune.core import values as V
from tinkertune.errors import NoLibraryError, UsageError

FEATURES = ("dashboard.widgets", "views.collections")
# §6.2 multi attributes a `--add-*` value can carry as a comma-separated list.
MULTI_KEYS = frozenset({"roles", "nouns", "libraryItemId"})


def _kv(items: list[str]) -> dict[str, str | list[str]]:
    """Parse `key=value` tokens (splitting on the first `=`) into a dict; a §6.2 multi
    attribute's value is further split on commas into a list."""
    out: dict[str, str | list[str]] = {}
    for item in items:
        key, sep, value = item.partition("=")
        # B1 fix round: a leading `-` means the token is an OPTION, never a
        # schema attribute key (every declared attribute name is a bare
        # camelCase identifier — see `core/values.py`'s `SCHEMA`), so
        # `--weird=value` must be refused exactly like `--dry-run` rather
        # than silently parsed as key `"--weird"` and then silently dropped
        # by `_typed_attrs` (which skips any key `attr_def` can't resolve).
        # Checked unconditionally, not only when `sep` is empty, so a
        # dash-prefixed token can never slip through `_kv` just because it
        # happens to contain an `=`.
        if not sep or key.startswith("-"):
            raise UsageError(f"expected key=value, got {item!r}")
        out[key] = [v for v in value.split(",") if v] if key in MULTI_KEYS else value
    return out


def _typed_attrs(type_: str, values: dict[str, str | list[str]]) -> dict[str, Any]:
    """`values` straight off the command line, typed per `SCHEMA` (§4.2) so a boolean
    like `enabled=true` becomes `True`, not the string `"true"` — `canonical()` requires
    an actual `bool`/`int`/`float` for those types and raises on a raw string. A key
    `attr_def` cannot resolve for `type_` (a relation name like `sourceProvider`, or
    `container`/`pair` on a tag mapping) is not an attribute at all and is silently
    skipped here; callers pull those straight out of the original `values` dict."""
    out: dict[str, Any] = {}
    for key, raw in values.items():
        d = V.attr_def(type_, key)
        if d is not None:
            out[key] = V.parse(d, raw)
    return out


def _resolve_token(etapi_token_file: str | None) -> tuple[str | None, str | None]:
    """(etapi_token_file, etapi_token) with the §3 priority `--etapi-token-file` >
    `$TINKERTUNE_ETAPI_TOKEN` > the default token file — mirrors `select()`'s own step 3
    resolution so `--write-marker`/`--parent` authenticate the same way the default
    probe would. Only the file-path cases give the marker something to persist for every
    later command (which reads the marker, never the environment, per `read_token`'s own
    contract) — a purely env-sourced token has no path to record, which is an inherent
    limitation of setting up this way rather than a bug here."""
    if etapi_token_file:
        return etapi_token_file, None
    if os.environ.get(TOKEN_ENV):
        return None, os.environ[TOKEN_ENV].strip()
    return str(DEFAULT_TOKEN_FILE), None


def _existing_library_under(backend: TriliumBackend, parent_id: str) -> str | None:
    """Live-reproduced finding (Task 24): `setup_library` (`backends/trilium/views.py`)
    decides whether to create a new top-level library note purely from `b.library_id is
    None` — true for every fresh `TriliumBackend`, so a second `tinkertune setup --parent
    <sameId>` unconditionally creates a SECOND `#tinkertuneLibrary` root under the same
    parent instead of reusing the first. Confirmed live against the owner's real Trilium:
    two distinct library roots after two `--parent` runs against one parent note — the
    same duplication-bug class the spec's `_load_roles` tree walk fixed one level down,
    just not guarded at this entry point. Fixing `setup_library` itself is out of this
    file's scope (`backends/`, owned by concurrent work this cycle); this is a read-only,
    `cli/setup.py`-local pre-flight so `--parent` cannot make it worse in the meantime.

    Fix round 2 (review-confirmed, MEDIUM, mirrored from `backends/trilium/views.py`'s
    identical `_existing_library_root` — the two must never diverge): more than one
    owned `#tinkertuneLibrary` note under `parent_id` must never be resolved by picking
    the first one found. This is not a hypothetical edge case — it is exactly the state
    the `setup_library` fix above left behind for anyone who ran `setup --parent` twice
    against the same parent before that fix landed, so the first thing adoption would do
    for someone who was actually bitten is pick one of their two libraries arbitrarily
    and write to it, silently splitting it further. Refuse instead, naming every
    candidate, mirroring `_load_roles`'s own "duplicate role → NoLibraryError, needs
    manual repair" precedent."""
    parent = backend.c.get_note(parent_id)
    candidates = [child["noteId"] for child in (backend.c.get_note(cid) for cid in parent.get("childNoteIds", []))
                  if any(a["name"] == S.LIBRARY_LABEL and a.get("noteId") == child["noteId"] for a in child.get("attributes", []))]
    if len(candidates) > 1:
        ids = sorted(candidates)
        raise NoLibraryError(
            f"parent {parent_id} has more than one #tinkertuneLibrary note under it ({', '.join(ids)}); "
            "setup cannot pick one for you — remove the stray or point at the one you want:",
            choices=tuple(f"tinkertune setup --write-marker {nid}" for nid in ids),
        )
    return candidates[0] if candidates else None


def _trilium_selection(cwd: Path, library_id: str | None, etapi_url: str | None, etapi_token_file: str | None) -> Selection:
    token_file, token = _resolve_token(etapi_token_file)
    # `--etapi-url` wins, then `$TINKERTUNE_ETAPI_URL`, then the constant — the same
    # order `config/selection.default_url` uses for step 3, so the URL `setup` bakes
    # into TINKERTUNE.md is the one the marker-less path would have found. Without
    # this an owner whose Trilium is not on 8080 has to pass `--etapi-url` to every
    # `setup` invocation or silently write a marker pointing at nothing.
    return Selection(1, "trilium", cwd, None, library_id, etapi_url or default_url(os.environ), token_file, token)


def _marker_path() -> Path:
    """Where `setup` writes the marker: the user-level path (out-of-band fix
    W6JFGbZAKiOt). `os.environ` is the real environment here, so HOME always exists."""
    d = M.user_config_dir(os.environ)
    if d is None:
        raise UsageError("cannot locate the user config directory: neither $XDG_CONFIG_HOME nor $HOME is set")
    d.mkdir(parents=True, exist_ok=True)
    return d / M.MARKER_NAME


def _warn_if_old(version: str | None) -> None:
    """§5.4: the version floor is enforced in `open()`, never here — a `setup` against a
    too-old Trilium still succeeds and records that version in the marker, after which
    every other command will exit 6 until Trilium is upgraded. A warning line here is the
    kindness `setup`'s report can afford that `open()`'s hard refusal cannot."""
    if version is not None and parse_version(version) < TriliumBackend.MIN_VERSION:
        floor = ".".join(map(str, TriliumBackend.MIN_VERSION))
        typer.echo(f"warning: Trilium {version} is below the minimum {floor} required by every other "
                   "tinkertune command; this library will be unusable until Trilium is upgraded", err=True)


def setup(
    ctx: typer.Context,
    parent: str | None = typer.Option(None, "--parent", help="create a library note under this parent (Trilium only)"),
    title: str = typer.Option("TinkerTune", "--title", help="title for the new library note"),
    write_marker: str | None = typer.Option(None, "--write-marker", help="point the user-level TINKERTUNE.md at an already-labelled library"),
    refresh_views: bool = typer.Option(False, "--refresh-views", help="recreate tool-owned labels/widgets this backend defines"),
    add_provider: list[str] = typer.Option([], "--add-provider", help="key=value … (providerName, adapter, roles, nouns, …); give this flag once per invocation"),
    add_pair: list[str] = typer.Option([], "--add-pair", help="key=value … (pairId, sourceProvider, libraryProvider, …); give this flag once per invocation"),
    add_tag_mapping: list[str] = typer.Option([], "--add-tag-mapping", help="key=value … (container, pair, tagValue, enabled); give this flag once per invocation"),
    etapi_url: str | None = typer.Option(None, "--etapi-url", help=f"default {DEFAULT_ETAPI_URL}"),
    etapi_token_file: str | None = typer.Option(None, "--etapi-token-file", help=f"default {DEFAULT_TOKEN_FILE}"),
) -> None:
    """Create a library, write/refresh its local marker, or add configuration notes.
    Never prompts (§2.9): every decision is an exit code plus choices on stderr."""
    g = ctx.obj

    # Fix round 1 (review-confirmed, HIGH): every value-taking `--add-*` option is
    # declared with `nargs=1` and recovers its remaining `key=value` tokens from the
    # single, invocation-wide `ctx.args` leftover list (`allow_extra_args` +
    # `ignore_unknown_options`, set on this command's registration) — there is no way
    # for click to tell us which leftover token belongs to which flag. With exactly one
    # value-taking `--add-*` flag this is unambiguous (everything left over is its own),
    # but with two or more, EVERY block's `_kv([add_X, *ctx.args])` sees every OTHER
    # block's trailing tokens too. `_kv` is last-token-wins, so a key both types declare
    # (pair & tag_mapping share exactly `enabled`) silently takes whichever block's value
    # happened to parse last — e.g. `--add-pair ... enabled=true ... --add-tag-mapping
    # ... enabled=false` writes `enabled=false` onto the PAIR too. `_typed_attrs` hides
    # the rest of the damage by silently dropping any key the OTHER type doesn't
    # declare, so the only visible symptom is exactly this one shared, load-bearing
    # flag flipping with no error, no warning, exit 0. Guessing which trailing token
    # belongs to which flag would just move the guess somewhere less visible; refusing
    # is the only honest option here (§2.9: a decision is an exit code, not a prompt).
    #
    # Fix round 2 (review-confirmed, HIGH): round 1's guard built `add_flags` from each
    # option's already-collapsed single value, so giving the SAME flag twice (click's
    # plain `nargs=1` behaviour: last occurrence silently wins, no error) never tripped
    # `len(add_flags) > 1` at all — `--add-pair A --add-pair B` exited 0, created only
    # B, and silently never created A. Confirmed with a minimal probe before this fix:
    # a non-multiple `str` option given twice yields the last value with exit 0 and no
    # warning. Declaring all three as repeatable (`list[str]`, default `[]`) makes every
    # occurrence visible instead of letting click discard it unseen, so a repeat is a
    # `len(...) > 1` on ONE flag's own list — the same shape as "two different flags
    # given", checked uniformly below instead of as a second special case.
    _ADD_FLAGS = (("--add-provider", add_provider), ("--add-pair", add_pair), ("--add-tag-mapping", add_tag_mapping))
    given = [f for f, v in _ADD_FLAGS if v]
    repeated = [f for f, v in _ADD_FLAGS if len(v) > 1]
    if repeated or len(given) > 1:
        offenders = ", ".join(sorted(set(given) | set(repeated)))
        raise UsageError(f"only one of {', '.join(f for f, _ in _ADD_FLAGS)} per `setup` invocation, given at most "
                         f"once each (every one of them consumes every trailing key=value token on the command "
                         f"line, so repeating one or combining two is silently ambiguous, never additive): {offenders}")

    # B1 fix (HIGH): with NO `--add-*` flag given, nothing downstream ever looks at
    # `ctx.args` — the registration on this command (`cli/__init__.py`) sets
    # `allow_extra_args=True, ignore_unknown_options=True` so click/typer never raises
    # on an unrecognised token itself, and this function used to just... not check.
    # `setup --bogus-flag`, `setup --dry-run`, and even a bare stray positional token
    # all fell straight through to the "nothing to do" report at the bottom, exit 0.
    # `allow_extra_args` is still needed (an active `--add-*` flag legitimately
    # recovers its own trailing `key=value` tokens from here, since click's `nargs=1`
    # gives us no other way to collect a variable-length tail), so the context
    # settings stay; the gap is this function's own failure to inspect the leftovers
    # when no `--add-*` flag claims them. Naming the first offending token (preferring
    # one that looks like an option, so `setup --bogus-flag value` names the flag, not
    # the value that follows it) is a usage error, always — never silently accepted.
    if not given and ctx.args:
        bad = next((a for a in ctx.args if a.startswith("-")), ctx.args[0])
        raise UsageError(f"no such option: {bad!r}" if bad.startswith("-") else f"unexpected argument: {bad!r}")

    if write_marker:
        sel = _trilium_selection(g.cwd, write_marker, etapi_url, etapi_token_file)
        backend = registry.make_backend(sel)
        lib = backend.open()  # verifies #tinkertuneLibrary (§5.1)
        _warn_if_old(lib.version)
        path = _marker_path()
        M.write_marker(path, M.Marker("trilium", lib.library_id, sel.etapi_url, sel.etapi_token_file, lib.version))
        typer.echo(f"wrote {path} for {lib.title} [{lib.library_id}]")
        return

    if parent:
        sel = _trilium_selection(g.cwd, None, etapi_url, etapi_token_file)
        backend = registry.make_backend(sel)
        # §4.4: check BEFORE creating anything — a partially-created library is the
        # worst outcome of a missing capability. `--parent` is Trilium-only, so the
        # backend's own declared set (never the open()-time Library.capabilities,
        # which does not exist yet) is what there is to check.
        F.check(FEATURES, TriliumBackend.CAPABILITIES)
        existing = _existing_library_under(backend, parent)
        if existing is not None:
            raise NoLibraryError(
                f"note {parent} already has a #tinkertuneLibrary note under it ({existing}); "
                "`setup --parent` would create a second, duplicate library root instead of reusing it. Use instead:",
                choices=(f"tinkertune setup --write-marker {existing}",),
            )
        lib = backend.setup(LibrarySpec(title, parent))
        _warn_if_old(lib.version)
        path = _marker_path()
        M.write_marker(path, M.Marker("trilium", lib.library_id, sel.etapi_url, sel.etapi_token_file, lib.version))
        typer.echo(f"created library {lib.title} [{lib.library_id}]; roles: {', '.join(sorted(lib.roles))}")
        typer.echo("widget layout and table columns are arranged once in the Trilium UI (docs/TRILIUM.md)")
        typer.echo(f"wrote {path}")
        return

    s = open_session(ctx, writing=False, allow_none=True)
    if s is None:
        raise NoLibraryError(
            "no TinkerTune library here or at the default Trilium; choose:",
            choices=("set up Trilium: tinkertune setup --parent <noteId>",
                     "set up an Obsidian vault (deferred; not available in this cycle)"),
        )

    did_something = False

    if refresh_views:
        F.check(FEATURES, s.library.capabilities)
        touched = s.backend.refresh_views()
        typer.echo("refreshed: " + (", ".join(touched) if touched else "nothing to do"))
        did_something = True

    if add_provider:
        values = _kv([add_provider[0], *ctx.args])
        name = values.get("providerName")
        if not name:
            raise UsageError("--add-provider needs providerName=<name>")
        note_id = s.backend.create_config("provider", str(name), _typed_attrs("provider", values), {})
        typer.echo(f"provider: {name} [{note_id}]")
        did_something = True

    if add_pair:
        values = _kv([add_pair[0], *ctx.args])
        pair_id = values.get("pairId")
        if not pair_id:
            raise UsageError("--add-pair needs pairId=<id>")
        relations: dict[str, str] = {}
        for role in ("sourceProvider", "libraryProvider"):
            name = values.get(role)
            if not name:
                raise UsageError(f"--add-pair needs {role}=<provider name>")
            prov = s.config.providers.get(str(name))
            if prov is None:
                raise UsageError(f"no provider named {name!r}; known: {', '.join(sorted(s.config.providers)) or 'none'}")
            relations[role] = prov.note_id
        note_id = s.backend.create_config("pair", str(pair_id), _typed_attrs("pair", values), relations)
        typer.echo(f"pair: {pair_id} [{note_id}]")
        did_something = True

    if add_tag_mapping:
        values = _kv([add_tag_mapping[0], *ctx.args])
        container_id = values.get("container")
        if not container_id:
            raise UsageError("--add-tag-mapping needs container=<containerId>")
        container = next((r for r in s.backend.list("source_container") if r.attributes.get("containerId") == container_id), None)
        if container is None:
            raise NoLibraryError(f"no Source Container with containerId {container_id!r}")
        relations = {"container": container.note_id}
        pair_name = values.get("pair")
        if pair_name:
            pair = s.config.pairs.get(str(pair_name))
            if pair is None:
                raise UsageError(f"no pair named {pair_name!r}; known: {', '.join(sorted(s.config.pairs)) or 'none'}")
            relations["pair"] = pair.note_id
        tag_value = values.get("tagValue", "")
        note_title = f"{container.title} → {tag_value}"
        note_id = s.backend.create_config("tag_mapping", note_title, _typed_attrs("tag_mapping", values), relations)
        typer.echo(f"tag mapping: {note_title} [{note_id}]")
        did_something = True

    if not did_something:
        typer.echo(f"library ok: {s.library.title} [{s.library.library_id}] ({s.library.backend})")
