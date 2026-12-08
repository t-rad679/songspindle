"""Preview the Sources dashboard against a real library WITHOUT migrating it.

Reads a library read-only over ETAPI, renders the view note's HTML with the production
`sources_dashboard_html`, and stands the three notes up as a throwaway subtree directly
under `root` — the real render note, the real HTML view, and the real shipped
`sources.js`. The owner can then click around the finished widget with their own data
before deciding to run `setup --refresh-views` and `sync` for real.

Nothing is written to the library being previewed. The read deliberately skips `open()`:
once the three Sources roles join REQUIRED_ROLES, `_build_library` refuses to open a
library that predates them (design 2026-10-20 §6.1), which is exactly the library this
script exists to preview. So it drives the role walk directly instead.

    .venv/bin/python docs/superpowers/spikes/sources_preview.py build --library iwILnAKRLFnd
    .venv/bin/python docs/superpowers/spikes/sources_preview.py teardown
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from songspindle.backends.trilium import schema as S
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.trilium.etapi import EtapiClient, read_token
from songspindle.core import sources as SRC
from songspindle.core.render import sources_dashboard_html

MARK = "songspindlePreview"
DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "songspindle" / "etapi-token"


def _client(args: argparse.Namespace) -> EtapiClient:
    return EtapiClient(args.etapi_url, read_token(str(args.token_file)))


def _read_only_backend(args: argparse.Namespace, c: EtapiClient) -> TriliumBackend:
    b = TriliumBackend(args.etapi_url, read_token(str(args.token_file)), None, client=c)
    b.library_id = args.library
    b.roles = b._load_roles(c.get_note(args.library))
    return b


def build(args: argparse.Namespace) -> int:
    c = _client(args)
    b = _read_only_backend(args, c)
    songs, albums = b.list("song"), b.list("album")
    links = {s.identity: b.read_links(s).links for s in songs
             if s.attributes.get("status") in SRC.ROW_STATUSES and s.system_children.get("Links")}
    html = sources_dashboard_html(songs, albums, links)
    reads = c.calls
    print(f"read {len(songs)} songs, {len(albums)} albums, {len(links)} Links notes in {reads} ETAPI calls (all reads)")

    dash, _ = c.create_note("root", "SongSpindle Sources preview (throwaway)", "book", "")
    did = dash["noteId"]
    c.create_attribute(did, "label", MARK, "")
    c.create_attribute(did, "label", "viewType", "dashboard")
    src, _ = c.create_note(did, SRC.SOURCES_TITLES[SRC.SOURCES_ROLE], "render", "")
    c.create_attribute(src["noteId"], "label", MARK, "")
    view, _ = c.create_note(src["noteId"], SRC.SOURCES_TITLES[SRC.SOURCES_VIEW_ROLE], "code", html, mime="text/html")
    c.create_attribute(view["noteId"], "label", MARK, "")
    script, _ = c.create_note(view["noteId"], SRC.SOURCES_TITLES[SRC.SOURCES_SCRIPT_ROLE], "code",
                              S.sources_script(), mime=SRC.SOURCES_SCRIPT_MIME)
    c.create_attribute(script["noteId"], "label", MARK, "")
    c.create_attribute(src["noteId"], "relation", "renderNote", view["noteId"])
    print(f"built: dashboard {did}, render {src['noteId']}, view {view['noteId']}, script {script['noteId']}")
    print(f"open #root/{did} in the Trilium app")
    print(f"library {args.library} was not written to (writes this run: 0)")
    print("then: .venv/bin/python docs/superpowers/spikes/sources_preview.py teardown")
    return 0


def teardown(args: argparse.Namespace) -> int:
    c = _client(args)
    tops = [n for n in c.search(f"#{MARK}", include_archived=True, fast=True) if "root" in n.get("parentNoteIds", [])]
    for n in tops:
        c.delete_note(n["noteId"])
        print(f"deleted {n['noteId']} ({n['title']}) and its subtree")
    left = c.search(f"#{MARK}", include_archived=True, fast=True)
    if left:
        print("RESIDUE: " + ", ".join(f"{n['noteId']} ({n['title']})" for n in left), file=sys.stderr)
        return 1
    print(f"sweep clean: no note carries #{MARK}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=("build", "teardown"))
    p.add_argument("--library", help="library note id to preview (required for build)")
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    args = p.parse_args(argv)
    if args.action == "build" and not args.library:
        p.error("build needs --library <note id>")
    return build(args) if args.action == "build" else teardown(args)


if __name__ == "__main__":
    raise SystemExit(main())
