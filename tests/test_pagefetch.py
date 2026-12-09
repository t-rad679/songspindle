"""`songspindle.pagefetch`: the one module that requests a store page (R32).

The real request code is `_request`; it is driven here with a fake session. `get` and
`head` are replaced for every test by `tests/conftest.py`, which is what keeps the suite
off the network (design spec §14), and the last two tests pin that stub."""
from songspindle import pagefetch
from songspindle.core.storepage import BLOCKED, response_verdict


class _Resp:
    def __init__(self, status, text="", ctype=""):
        self.status_code, self.text, self.headers = status, text, {"Content-Type": ctype}


class _Session:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.calls = resp, exc, []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        if self.exc:
            raise self.exc
        return self.resp


def test_one_get_with_a_browser_user_agent_and_nothing_more():
    s = _Session(_Resp(200, "<html>page</html>", "text/html; charset=utf-8"))
    f = pagefetch._request("GET", "https://a.example/p", timeout=5, session=s)
    assert f == pagefetch.Fetched("https://a.example/p", 200, "<html>page</html>", "", "text/html; charset=utf-8")
    assert len(s.calls) == 1
    method, url, kw = s.calls[0]
    assert method == "GET" and kw["headers"] == {"User-Agent": pagefetch.UA} and kw["timeout"] == 5
    assert kw["allow_redirects"] is True
    assert "Mozilla/5.0" in pagefetch.UA


def test_a_transport_failure_is_reported_not_raised():
    import requests
    f = pagefetch._request("GET", "https://a.example/p", timeout=5, session=_Session(exc=requests.ConnectionError("refused")))
    assert f.status is None and f.text == "" and f.error.startswith("ConnectionError")
    assert response_verdict(f.status, f.text, f.error)[0] == BLOCKED


def test_a_head_reads_no_body():
    f = pagefetch._request("HEAD", "https://a.example/t.wav", timeout=5, session=_Session(_Resp(200, "ignored", "audio/wav")))
    assert f.status == 200 and f.text == "" and f.content_type == "audio/wav"


def test_the_suite_never_reaches_the_network(store_pages):
    f = pagefetch.get("https://bandcamp.com/anything")
    assert f.status is None and "stubbed" in f.error
    assert response_verdict(f.status, f.text, f.error)[0] == BLOCKED, "unregistered means blocked"
    assert pagefetch.head("https://x.example/a.mp3").status is None
    assert store_pages.calls == [("GET", "https://bandcamp.com/anything"), ("HEAD", "https://x.example/a.mp3")]


def test_a_test_can_serve_a_page(store_pages):
    store_pages.serve("https://a.example/p", "<html>hi</html>")
    store_pages.serve("https://a.example/gone", status=404)
    assert pagefetch.get("https://a.example/p") == pagefetch.Fetched("https://a.example/p", 200, "<html>hi</html>", "", "text/html")
    assert pagefetch.get("https://a.example/gone").status == 404


class _Proc:
    def __init__(self, stdout=b"", stderr=b"", returncode=0):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def test_without_a_session_one_curl_call_with_the_browser_user_agent(monkeypatch):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return _Proc((b"<html>page</html>" + pagefetch._TRAILER.encode() + b"200\ntext/html; charset=utf-8"))
    monkeypatch.setattr(pagefetch.subprocess, "run", run)
    monkeypatch.setattr(pagefetch.shutil, "which", lambda _: "/usr/bin/curl")
    f = pagefetch._request("GET", "https://a.example/p", timeout=5, session=None)
    assert f == pagefetch.Fetched("https://a.example/p", 200, "<html>page</html>", "", "text/html; charset=utf-8")
    assert len(calls) == 1 and calls[0][-1] == "https://a.example/p" and calls[0][-2] == "--"
    assert pagefetch.UA in calls[0] and "-L" in calls[0]
    assert not {"-b", "-c", "--cookie", "--cookie-jar"} & set(calls[0]), "no cookies"


def test_a_curl_head_reads_no_body(monkeypatch):
    calls = []
    monkeypatch.setattr(pagefetch.subprocess, "run",
                        lambda cmd, **kw: calls.append(cmd) or _Proc(pagefetch._TRAILER.encode() + b"200\naudio/wav"))
    monkeypatch.setattr(pagefetch.shutil, "which", lambda _: "/usr/bin/curl")
    f = pagefetch._request("HEAD", "https://a.example/t.wav", timeout=5, session=None)
    assert f.status == 200 and f.text == "" and f.content_type == "audio/wav"
    assert "-I" in calls[0]


def test_a_curl_transport_failure_is_blocked_not_raised(monkeypatch):
    monkeypatch.setattr(pagefetch.subprocess, "run",
                        lambda cmd, **kw: _Proc(pagefetch._TRAILER.encode() + b"000\n", b"curl: (6) Could not resolve host", 6))
    monkeypatch.setattr(pagefetch.shutil, "which", lambda _: "/usr/bin/curl")
    f = pagefetch._request("GET", "https://nowhere.example/p", timeout=5, session=None)
    assert f.status is None and "Could not resolve host" in f.error
    assert response_verdict(f.status, f.text, f.error)[0] == BLOCKED


def test_bandcamps_client_challenge_is_blocked():
    page = '<!DOCTYPE html><html><head><title>Client Challenge</title><script src="/_fs-ch-1T1wmsGaOgGaSxcX/script.js"></script>'
    assert response_verdict(200, page)[0] == BLOCKED
