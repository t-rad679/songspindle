"""Audit every recorded link in a library against the page it came from.

Reads the library READ-ONLY, fetches each candidate link's page once, and asks two
questions of it: **is this even the right release**, and **is the price right**. It never
writes — not to the library, not to the page — and it is not a `validate` check on purpose:
`validate` is local, offline and deterministic (§9.5), and a verdict that depends on a live
page is none of those.

Why it exists, in the order the two findings matter:

Fourteen of the owner's links pointed at a different release than they claimed. A store
serves its page by the numeric id and never reads the slug, so
`beatport.com/release/vital-signs-remixed/4187062` renders "Bass Mode Pop Punk" by Dj
Nastypants, and every one of those URLs read exactly right. One of them even survived a
hand check, because its release shared a track TITLE with the one wanted and differed only
in the mix.

And sixteen prices had the leading digit dropped — $14.99 as $4.99, $1.49 as $.49 — which
is invisible on a dashboard, because $4.99 is a plausible album price, and which skewed the
Sources bundle ranking by up to 11x.

Release and price are reported as two columns (R32). A price the tool cannot read never
hides a release check that ran: on 2026-12-04, six links came back `unreadable` because a
failed price read had overwritten a release verdict. A page that sells something else is
not priced at all, because what a page nobody wanted charges is not information. A page
the store will not show to a script (401/403/429/503, a challenge, a network error) is
`blocked`, not `dead`; it prints no command, since the page may be perfectly good.
`dead` is 404/410 only.

Every finding is printed as a ready-to-run `songspindle link amend` or `link reject`
command. The script stops there deliberately: a page it misread would otherwise write
itself into the library unattended, and `--reason` is the owner's to write.

    .venv/bin/python tools/link_audit.py --library iwILnAKRLFnd
    .venv/bin/python tools/link_audit.py --library iwILnAKRLFnd --seller bandcamp.com
    .venv/bin/python tools/link_audit.py --library iwILnAKRLFnd --json > audit.json
    # --json: stdout is only the JSON (progress goes to stderr); each result has
    # release, release_message, price, price_message

Exit 0 when nothing disagrees, 1 when something does, 2 on a usage or connection problem.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import requests

from songspindle import pagefetch
from songspindle.backends.trilium.backend import TriliumBackend
from songspindle.backends.trilium.etapi import EtapiClient, read_token
from songspindle.core import sources as SRC
from songspindle.core.storepage import (BLOCKED, CURRENCY, DEAD, MISMATCH, OK, SOFT, SUSPECT, UNCHECKABLE, UNREADABLE,
                                       WRONG_RELEASE, audit_price, audit_release, evidence_of, page_prices, page_release,
                                       response_verdict, tralbum_details_url)

DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "songspindle" / "etapi-token"
SKIPPED = "-"
# Verdicts worth the owner's attention, worst first. Each has a different remedy, which is
# why they are not one bucket: a page that is gone or sells something else is rejected and
# re-researched, a misread price or currency is amended in place, a suspect page is looked at.
RELEASE_LOUD = (WRONG_RELEASE, DEAD, SUSPECT)
PRICE_LOUD = (MISMATCH, CURRENCY)
RELEASE_ALL = (*RELEASE_LOUD, BLOCKED, OK, UNREADABLE, UNCHECKABLE, SKIPPED)
PRICE_ALL = (*PRICE_LOUD, OK, SOFT, UNREADABLE, UNCHECKABLE, SKIPPED)
WHY = {WRONG_RELEASE: "this page sells something else", DEAD: "this page is gone"}

def _backend(args: argparse.Namespace) -> tuple[TriliumBackend, EtapiClient]:
    """A read-only backend. Deliberately skips `open()`: `open()` resolves the library
    through the marker and config, which this script does not need and should not require
    the owner to have pointed at the library being audited. Nothing here writes.
    """
    c = EtapiClient(args.etapi_url, read_token(str(args.token_file)))
    b = TriliumBackend(args.etapi_url, read_token(str(args.token_file)), None, client=c)
    b.library_id = args.library
    b.roles = b._load_roles(c.get_note(args.library))
    return b, c


def _rows(b: TriliumBackend, seller: str | None) -> list[dict[str, Any]]:
    """One entry per candidate link on a song the dashboard shows, with the song it is on."""
    out: list[dict[str, Any]] = []
    for s in b.list("song"):
        if s.attributes.get("status") not in SRC.ROW_STATUSES or not s.system_children.get("Links"):
            continue
        doc = b.read_links(s)
        if not doc.ok:
            print(f"! {s.identity}: Links note does not parse ({doc.error}); skipped", file=sys.stderr)
            continue
        for l in doc.links:
            if not isinstance(l, dict) or l.get("status") != "candidate":
                continue
            url = str(l.get("url") or "")
            dom = SRC.seller_domain(url)
            if seller and not (dom == seller or dom.endswith("." + seller)):
                continue
            ev = evidence_of(s.attributes)
            out.append({"identity": s.identity, "label": s.title, "url": url, "seller": dom,
                        "recorded": str(l.get("price") or ""), "scope": str(l.get("release_scope") or ""),
                        "title": ev["track_title"], "isrc": ev["isrc"], "artists": ev["artists"],
                        "duration_ms": ev["duration_ms"], "album_name": ev["album_name"],
                        "release_title": str(l.get("release_title") or "")})
    return out


def audit_rows(rows: list[dict[str, Any]], *, delay: float = 1.0, timeout: float = 20.0, prices_only: bool = False,
               session: Any = None, out=print) -> list[dict[str, Any]]:
    """Fetch each distinct page once and audit every link on it: release first, then price,
    each in its own column. Fetched once per URL but audited once per LINK: an album
    recorded on five songs is five entries in five Links notes, each amendable only on its
    own song, so each gets its own row and its own command."""
    fetched: dict[str, tuple[tuple[str, str] | None, dict | None, dict]] = {}
    results = []
    for i, r in enumerate(rows, 1):
        url = r["url"]
        if url not in fetched:
            if fetched and delay:
                time.sleep(delay)
            f = pagefetch.get(url, timeout=timeout, session=session)
            gate = response_verdict(f.status, f.text, f.error)
            details = None
            if not gate and tralbum_details_url(f.text) is not None:
                if delay:   # #10: the API answer is a second Bandcamp request; keep the pace
                    time.sleep(delay)
                details = pagefetch.tralbum_details(f.text, timeout=timeout, session=session)
            fetched[url] = (gate, None, {}) if gate else (None, page_release(f.text, details), page_prices(f.text, details))
        gate, release, prices = fetched[url]
        if gate is not None:
            rv, rm, pv, pm = gate[0], gate[1], SKIPPED, ""
        else:
            if prices_only:
                rv, rm = SKIPPED, "release check skipped (--prices-only)"
            else:
                rv, rm = audit_release(release, track_title=r["title"], artists=r["artists"], isrc=r["isrc"],
                                       release_title=r["release_title"], duration_ms=r.get("duration_ms"),
                                       album_name=r.get("album_name") or "")
            if rv == WRONG_RELEASE:
                pv, pm = SKIPPED, "not priced: the page sells something else"
            else:
                pv, pm = audit_price(r["recorded"], prices)
        results.append({**r, "release": rv, "release_message": rm, "price": pv, "price_message": pm})
        out(f"[{i}/{len(rows)}] {rv:15s} {pv:11s} {r['label'][:44]:44s} {rm}" + (f" | price: {pm}" if pm else ""))
    return results


def report(results: list[dict[str, Any]], out=print) -> int:
    """Counts per column, then a command for each loud finding. Exit 1 when something
    disagrees with its page, 0 otherwise; `blocked` is listed but is not a disagreement."""
    rc = {v: sum(1 for x in results if x["release"] == v) for v in RELEASE_ALL}
    pc = {v: sum(1 for x in results if x["price"] == v) for v in PRICE_ALL}
    out("\nrelease: " + " · ".join(f"{n} {v}" for v, n in rc.items() if n))
    out("price:   " + " · ".join(f"{n} {v}" for v, n in pc.items() if n))
    loud = [x for x in results if x["release"] in RELEASE_LOUD or x["price"] in PRICE_LOUD]
    loud.sort(key=lambda x: (RELEASE_LOUD.index(x["release"]) if x["release"] in RELEASE_LOUD else len(RELEASE_LOUD),
                             PRICE_LOUD.index(x["price"]) if x["price"] in PRICE_LOUD else len(PRICE_LOUD)))
    if loud:
        out("\nEach of these, with a reason you have checked yourself:\n")
        for x in loud:
            if x["release"] in (WRONG_RELEASE, DEAD):
                out(f"  # {x['label']} — {x['release']}: {x['release_message']}")
                out(f"  songspindle link reject {x['identity']} --url '{x['url']}' \\\n"
                    f"      --reason '<why>'   # {WHY[x['release']]}; the track goes back in the queue\n")
                continue
            if x["release"] == SUSPECT:
                # No command: a suspect verdict is this tool saying it cannot tell. Offering
                # a reject here would turn its own uncertainty into the owner's deletion.
                out(f"  # {x['label']} — {x['release']}: {x['release_message']}")
                out(f"  open   {x['url']}\n"
                    f"  # then `link amend` if only the title differs, `link reject` if the page is wrong\n")
            if x["price"] in PRICE_LOUD:
                out(f"  # {x['label']} — price {x['price']}: {x['price_message']}")
                out(f"  songspindle link amend {x['identity']} --url '{x['url']}' \\\n"
                    f"      --price '<the price on the page>' --reason '<why>'\n")
    blocked = [x for x in results if x["release"] == BLOCKED]
    if blocked:
        out("\nCould not read (blocked) — not a finding about the page; confirm these by eye, no command:")
        for x in blocked:
            out(f"  {x['label']}: {x['url']} ({x['release_message']})")
    return 1 if loud else 0


def audit(args: argparse.Namespace) -> int:
    b, c = _backend(args)
    rows = _rows(b, args.seller)
    pages = {r["url"] for r in rows}
    # With --json, stdout carries the JSON and nothing else, so `--json > audit.json` parses;
    # the progress lines and the report go to stderr.
    out = (lambda *a: print(*a, file=sys.stderr)) if args.json else print
    out(f"{len(rows)} link(s) across {len(pages)} distinct page(s) ({c.calls} ETAPI calls, all reads)\n")
    # No session: pagefetch goes through the system curl, which Bandcamp still serves
    # (it answers python-requests with a challenge page).
    results = audit_rows(rows, delay=args.delay, timeout=args.timeout, prices_only=args.prices_only, out=out)
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return report(results, out=out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--library", required=True, help="library note id to audit")
    p.add_argument("--seller", help="only links on this domain, e.g. bandcamp.com (matches subdomains)")
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    p.add_argument("--delay", type=float, default=1.0, help="seconds between page requests (default 1)")
    p.add_argument("--timeout", type=float, default=20.0)
    p.add_argument("--json", action="store_true", help="print the full result list as JSON on stdout; progress and the report go to stderr")
    p.add_argument("--prices-only", action="store_true", help="skip the release check and audit prices alone")
    args = p.parse_args(argv)
    try:
        return audit(args)
    except (requests.RequestException, OSError) as exc:
        print(f"could not reach the library: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
