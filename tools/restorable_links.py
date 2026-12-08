"""List rejected links that a RETIRED hard rule rejected, and separately those rejected by judgement.

Reads the library READ-ONLY and writes nothing. For every rejected link that no LIVE hard
rule (`hard_rule_rejection`) still rejects, it asks which of two things happened:

  retired-rule   a rule since retired would have fired on it (R29 retired the format
                 clause: a non-empty `formats` list with nothing CDJ-playable in it; R30
                 retired the direct-file-URL clause). These
                 were rejected by a rule that no longer exists, so they are recoverable. A
                 ready-to-run `songspindle link restore` is printed for each.
  judgement      no rule, live or retired, fires. The owner or a page audit rejected it
                 (wrong release, wrong track...). Listed one line each with NO command:
                 restore only if that judgement was itself wrong.

`--reason` on a restore is the owner's to write, so the tool stops at printing, for the
same reason `link_audit.py` does.

    .venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd
    .venv/bin/python tools/restorable_links.py --library iwILnAKRLFnd --json > restorable.json

With --json, stdout is pure JSON (every row, with a `group` field and `retired_rule`); the
text summary is skipped entirely.

Exit 0 when the retired-rule group is empty, 1 when it is not, 2 on a usage or connection problem.
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path
from typing import Any

import requests

from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.trilium.etapi import EtapiClient, EtapiError, read_token
from songspindle.core.crates import PLAYABLE
from songspindle.errors import SongSpindleError
from songspindle.core.links import hard_rule_rejection, is_direct_file_url

# Module-local, exactly as `tools/link_audit.py:52-53` defines them — the etapi module
# exports neither.
DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "songspindle" / "etapi-token"


def _backend(args: argparse.Namespace) -> TriliumBackend:
    """A read-only backend. Deliberately skips `open()` for `link_audit.py`'s reason:
    `open()` resolves the library through the marker and config, which this script does
    not need and should not require the owner to have pointed at the library being read."""
    c = EtapiClient(args.etapi_url, read_token(str(args.token_file)))
    b = TriliumBackend(args.etapi_url, read_token(str(args.token_file)), None, client=c)
    b.library_id = args.library
    b.roles = b._load_roles(c.get_note(args.library))
    return b


def _retired_rule_fires(link: dict[str, Any]) -> str:
    """The old rejection reason if a RETIRED hard rule would fire on `link`, else "".

    Tests the link itself against each retired rule, NOT the stored reason string (R29:
    eligibility is never a reason-string match). Lists retired rules, so a future
    retirement adds one clause here.
    """
    if is_direct_file_url(str(link.get("url") or "")):  # R30: the direct-file-URL clause
        return "direct file link — no source page"
    formats = [str(f).lower() for f in (link.get("formats") or [])]
    if formats and not any(f in PLAYABLE for f in formats):  # R29: the format clause
        return f"no CDJ-playable format ({', '.join(formats)})"
    return ""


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
            retired = _retired_rule_fires(l)
            out.append({"group": "retired-rule" if retired else "judgement", "retired_rule": retired,
                        "identity": s.identity, "title": s.title, "url": str(l.get("url") or ""),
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
    except (requests.RequestException, OSError, SongSpindleError, EtapiError) as exc:
        print(f"could not reach the library: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 1 if any(r["group"] == "retired-rule" for r in rows) else 0
    retired = [r for r in rows if r["group"] == "retired-rule"]
    judged = [r for r in rows if r["group"] == "judgement"]
    if not rows:
        print("nothing to report: every rejected link is still rejected by a live hard rule")
    if retired:
        print(f"{len(retired)} rejected by a retired rule, on {len({r['identity'] for r in retired})} song(s):\n")
        for r in retired:
            print(f"# {r['title']} ({r['song_status']}) — was: {r['was_rejected_for']}")
            print(f"songspindle link restore {shlex.quote(r['identity'])} --url {shlex.quote(r['url'])} --reason '<why this was rejected in error>'\n")
    if judged:
        by_reason: dict[str, int] = {}
        for r in judged:
            by_reason[r["was_rejected_for"]] = by_reason.get(r["was_rejected_for"], 0) + 1
        print(f"{len(judged)} rejected by judgement, not by a rule — restore only if that judgement was itself wrong:\n")
        for reason, n in sorted(by_reason.items(), key=lambda kv: -kv[1]):
            print(f"  {n:>4}  {reason[:100]}{'…' if len(reason) > 100 else ''}")
        print()
        for r in judged:
            why = r["was_rejected_for"]
            print(f"  {r['title']} | {r['url']} | {why[:100]}{'…' if len(why) > 100 else ''}")
    return 1 if retired else 0


if __name__ == "__main__":
    sys.exit(main())
