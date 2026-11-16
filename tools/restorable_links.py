"""List every rejected link that a live hard rule no longer rejects.

Reads the library READ-ONLY and writes nothing — not to the library, not to a page. It
asks one local question of each rejected link: would `hard_rule_rejection` still reject
it? A `no` means the rule that rejected it has been retired (R29 retired the format
clause), so the link is recoverable and the owner may want it back.

It prints a ready-to-run `tinkertune link restore` per finding and stops there, for
`link_audit.py`'s reason: a tool that misread something would otherwise write itself into
the library unattended, and `--reason` is the owner's to write.

    .venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd
    .venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd --json > restorable.json

Exit 0 when nothing is restorable, 1 when something is, 2 on a usage or connection problem.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import requests

from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.trilium.etapi import EtapiClient, read_token
from tinkertune.core.links import hard_rule_rejection

# Module-local, exactly as `tools/link_audit.py:52-53` defines them — the etapi module
# exports neither.
DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "tinkertune" / "etapi-token"


def _backend(args: argparse.Namespace) -> TriliumBackend:
    """A read-only backend. Deliberately skips `open()` for `link_audit.py`'s reason:
    `open()` resolves the library through the marker and config, which this script does
    not need and should not require the owner to have pointed at the library being read."""
    c = EtapiClient(args.etapi_url, read_token(str(args.token_file)))
    b = TriliumBackend(args.etapi_url, read_token(str(args.token_file)), None, client=c)
    b.library_id = args.library
    b.roles = b._load_roles(c.get_note(args.library))
    return b


def restorable(b: TriliumBackend) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in b.list("song"):
        if not s.system_children.get("Links"):
            continue
        doc = b.read_links(s)
        if not doc.ok:
            print(f"! {s.identity}: Links note does not parse ({doc.error}); skipped", file=sys.stderr)
            continue
        for l in doc.links:
            if not isinstance(l, dict) or l.get("status") != "rejected":
                continue
            probe = {**l, "status": "candidate", "rejected_reason": ""}
            still = hard_rule_rejection(probe)
            if still:
                continue
            out.append({"identity": s.identity, "title": s.title, "url": str(l.get("url") or ""),
                        "was_rejected_for": str(l.get("rejected_reason") or ""),
                        "formats": [str(f) for f in (l.get("formats") or [])],
                        "trust": l.get("trust"), "quality": l.get("quality"),
                        "price": str(l.get("price") or ""), "song_status": s.attributes.get("status")})
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--library", required=True, help="library note id to read")
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    p.add_argument("--json", action="store_true", help="print the full result list as JSON")
    args = p.parse_args(argv)
    try:
        rows = restorable(_backend(args))
    except (requests.RequestException, OSError) as exc:
        print(f"could not reach the library: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    if not rows:
        print("nothing restorable: every rejected link is still rejected by a live hard rule")
        return 0
    by_reason: dict[str, int] = {}
    for r in rows:
        by_reason[r["was_rejected_for"]] = by_reason.get(r["was_rejected_for"], 0) + 1
    print(f"{len(rows)} restorable link(s) on {len({r['identity'] for r in rows})} song(s):\n")
    for reason, n in sorted(by_reason.items(), key=lambda kv: -kv[1]):
        print(f"  {n:>4}  {reason}")
    print()
    for r in rows:
        print(f"# {r['title']} ({r['song_status']}) — was: {r['was_rejected_for']}")
        print(f"tinkertune link restore {r['identity']} --url {r['url']} --reason '<why this was rejected in error>'\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
