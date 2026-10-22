"""Audit every recorded link price in a library against the page it came from.

Reads the library READ-ONLY, fetches each candidate link's page once, and reports where
the recorded price and the page disagree. It never writes — not to the library, not to the
page — and it is not a `validate` check on purpose: `validate` is local, offline and
deterministic (§9.5), and a verdict that depends on a live page is none of those.

Why it exists: four Bandcamp prices in the owner's library had the leading digit missing
($14.99 recorded as $4.99, $11 as $1). Nothing in the recorded data could have caught that
— $4.99 is a plausible album price — and the error quietly skewed the Sources dashboard's
cost-per-track ranking by up to 11x. The only witness is the page, and the only way to
check 60 of them is to fetch them.

Every mismatch is printed as a ready-to-run `tinkertune link amend` command. The script
stops there deliberately: a price it misread would otherwise write itself into the library
unattended, and `--reason` is the owner's to write.

    .venv/bin/python tools/price_audit.py --library iwILnAKRLFnd
    .venv/bin/python tools/price_audit.py --library iwILnAKRLFnd --seller bandcamp.com
    .venv/bin/python tools/price_audit.py --library iwILnAKRLFnd --json > audit.json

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

from tinkertune.backends.trilium.backend import TriliumBackend
from tinkertune.backends.trilium.etapi import EtapiClient, read_token
from tinkertune.core import sources as SRC
from tinkertune.core.prices import CURRENCY, DEAD, MISMATCH, OK, SOFT, UNCHECKABLE, UNREADABLE, audit_price, page_prices

DEFAULT_URL = "http://localhost:37840/etapi"
DEFAULT_TOKEN = Path.home() / ".config" / "tinkertune" / "etapi-token"
# A real browser's string. Several label stores serve a different, price-free page to an
# obvious script, which would read as `unreadable` for every link on that domain.
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
# Verdicts worth the owner's attention, in the order they are reported. Each one has a
# different remedy, which is why they are not one bucket: a dead page is rejected, a
# misread price or currency is amended.
LOUD = (DEAD, MISMATCH, CURRENCY)
QUIET = (OK, SOFT, UNCHECKABLE, UNREADABLE)
REMEDY = {DEAD: "reject", MISMATCH: "amend", CURRENCY: "amend"}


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
            out.append({"identity": s.identity, "label": s.title, "url": url, "seller": dom,
                        "recorded": str(l.get("price") or ""), "scope": str(l.get("release_scope") or "")})
    return out


def _fetch(session: requests.Session, url: str, timeout: float) -> tuple[str, str]:
    try:
        r = session.get(url, timeout=timeout, allow_redirects=True)
    except requests.RequestException as exc:
        return "", f"{type(exc).__name__}: {exc}"
    if r.status_code != 200:
        return "", f"HTTP {r.status_code}"
    return r.text, ""


def audit(args: argparse.Namespace) -> int:
    b, c = _backend(args)
    rows = _rows(b, args.seller)
    pages = {r["url"] for r in rows}
    print(f"{len(rows)} link(s) across {len(pages)} distinct page(s) ({c.calls} ETAPI calls, all reads)\n")

    session = requests.Session()
    session.headers["User-Agent"] = UA
    # Fetched once per URL, but audited once per LINK. An album recorded on five songs is
    # five separate entries in five separate Links notes, each amendable only on its own
    # song — the first version deduplicated the rows as well as the requests, printed one
    # `link amend` command for an album five songs shared, and left four of them wrong. The
    # Sources dashboard then went on showing the old price, because a bundle's figure comes
    # from whichever row it is attributed to.
    fetched: dict[str, tuple[str, str]] = {}
    results = []
    for i, r in enumerate(rows, 1):
        if r["url"] not in fetched:
            if fetched:
                time.sleep(args.delay)
            fetched[r["url"]] = _fetch(session, r["url"], args.timeout)
        html, err = fetched[r["url"]]
        if err:
            verdict, message = DEAD, err
        else:
            verdict, message = audit_price(r["recorded"], page_prices(html))
        results.append({**r, "verdict": verdict, "message": message})
        print(f"[{i}/{len(rows)}] {verdict:11s} {r['label'][:48]:48s} {message}")

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))

    counts = {v: sum(1 for x in results if x["verdict"] == v) for v in (*LOUD, *QUIET)}
    print("\n" + " · ".join(f"{n} {v}" for v, n in counts.items() if n))
    loud = [x for x in results if x["verdict"] in LOUD]
    if loud:
        print("\nEach of these, with a reason you have checked yourself:\n")
        for x in loud:
            print(f"  # {x['label']} — {x['verdict']}: {x['message']}")
            if REMEDY[x["verdict"]] == "reject":
                print(f"  tinkertune link reject {x['identity']} --url '{x['url']}' \\\n"
                      f"      --reason '<why>'   # a gone page is re-researched, not corrected\n")
            else:
                print(f"  tinkertune link amend {x['identity']} --url '{x['url']}' \\\n"
                      f"      --price '<the price on the page>' --reason '<why>'\n")
    return 1 if loud else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--library", required=True, help="library note id to audit")
    p.add_argument("--seller", help="only links on this domain, e.g. bandcamp.com (matches subdomains)")
    p.add_argument("--etapi-url", default=DEFAULT_URL)
    p.add_argument("--token-file", type=Path, default=DEFAULT_TOKEN)
    p.add_argument("--delay", type=float, default=1.0, help="seconds between page requests (default 1)")
    p.add_argument("--timeout", type=float, default=20.0)
    p.add_argument("--json", action="store_true", help="also print the full result list as JSON")
    args = p.parse_args(argv)
    try:
        return audit(args)
    except (requests.RequestException, OSError) as exc:
        print(f"could not reach the library: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
