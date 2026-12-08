"""tools/link_audit.py (R32 D6): blocked is not dead, and a price verdict never hides the
release verdict. The script is loaded from its path because tools/ is not a package; its
page requests go through songspindle.pagefetch, which tests/conftest.py stubs."""
import importlib.util
from pathlib import Path

from tests.helpers import bandcamp_page

_SPEC = importlib.util.spec_from_file_location("link_audit", Path(__file__).resolve().parents[1] / "tools" / "link_audit.py")
LA = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(LA)

URL = "https://skysia.bandcamp.com/album/overture-remixes"
OVERTURE = [("Aperture (Seeker Remix)", 223.295), ("Rocketship (Skysia Remix)", 198.428)]


def _row(url=URL, recorded="$7", duration_ms=223295):
    return {"identity": "isrc:QZZ8A2432980", "label": "Skysia - Aperture (Seeker Remix)", "url": url,
            "seller": "skysia.bandcamp.com", "recorded": recorded, "scope": "album", "title": "Aperture (Seeker Remix)",
            "isrc": "QZZ8A2432980", "artists": ["Skysia", "Seeker"], "duration_ms": duration_ms,
            "release_title": "Overture (Remixes)"}


def _run(rows, **kw):
    lines = []
    results = LA.audit_rows(rows, delay=0, out=lines.append, **kw)
    code = LA.report(results, out=lines.append)
    return results, code, "\n".join(lines)


def test_a_page_the_store_will_not_show_is_blocked_and_prints_no_command():
    results, code, text = _run([_row()])                      # never served: a network error
    assert results[0]["release"] == "blocked" and results[0]["price"] == LA.SKIPPED
    assert code == 0 and "link reject" not in text and "link amend" not in text
    assert URL in text, "listed for the owner to look at, with no command"


def test_dead_is_404_and_410_only_and_prints_a_reject(store_pages):
    store_pages.serve(URL, status=404)
    results, code, text = _run([_row()])
    assert results[0]["release"] == "dead" and code == 1 and "songspindle link reject" in text
    store_pages.serve(URL, status=403)
    assert _run([_row()])[0][0]["release"] == "blocked"


def test_an_unreadable_price_never_hides_the_release_verdict(store_pages):
    """The 2026-12-04 run: six links came back `unreadable` because the failed price read
    overwrote a release check that had passed."""
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE, price=None))
    results, code, _ = _run([_row()])
    assert results[0]["release"] == "ok" and results[0]["price"] == "unreadable" and code == 0


def test_both_columns_are_reported_and_a_price_finding_prints_an_amend(store_pages):
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE))
    results, code, text = _run([_row(recorded="$4.99")])
    assert (results[0]["release"], results[0]["price"]) == ("ok", "mismatch")
    assert code == 1 and "songspindle link amend" in text


def test_a_wrong_release_is_not_priced(store_pages):
    store_pages.serve(URL, bandcamp_page("Dj Nastypants", "Bass Mode Pop Punk", [("Akira", 200.0)]))
    results, code, text = _run([_row(recorded="$4.99")])
    assert results[0]["release"] == "wrong-release" and results[0]["price"] == LA.SKIPPED
    assert "songspindle link reject" in text and "link amend" not in text


def test_duration_reaches_the_audit(store_pages):
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", [("Aperture (Seeker Remix)", 260.0)]))
    assert _run([_row()])[0][0]["release"] == "suspect-release", "same title, 37 s longer"


def test_each_page_is_fetched_once_and_audited_per_link(store_pages):
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE))
    results, _, _ = _run([_row(), {**_row(), "identity": "isrc:QZZEB2531151", "title": "Rocketship - Skysia Remix",
                                   "artists": ["Jaenga", "Skysia"], "duration_ms": 198428}])
    assert [r["release"] for r in results] == ["ok", "ok"] and store_pages.calls == [("GET", URL)]


def test_json_stdout_is_only_the_json(store_pages, monkeypatch, capsys):
    """`--json > audit.json` must parse: progress and the report go to stderr."""
    import json

    class _C:
        calls = 0
    store_pages.serve(URL, bandcamp_page("Skysia", "Overture (Remixes)", OVERTURE))
    monkeypatch.setattr(LA, "_backend", lambda args: (None, _C()))
    monkeypatch.setattr(LA, "_rows", lambda b, seller: [_row()])
    assert LA.main(["--library", "x", "--json", "--delay", "0"]) == 0
    cap = capsys.readouterr()
    assert json.loads(cap.out)[0]["release"] == "ok"
    assert "link(s) across" in cap.err and "release:" in cap.err
