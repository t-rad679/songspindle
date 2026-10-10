import json
import pytest
import requests
from tinkertune.backends.trilium.etapi import EtapiClient, EtapiError, parse_version, read_token
from tinkertune.errors import BackendUnreachable, UsageError


class Resp:
    def __init__(self, status, body=None, text=None):
        self.status_code, self._body, self.text = status, body, text if text is not None else (json.dumps(body) if body is not None else "")
    def json(self):
        return self._body


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_auth_header_and_app_info():
    s = Session([Resp(200, {"appVersion": "0.106.0", "dbVersion": 233})])
    c = EtapiClient("http://x:8080/etapi/", "tok", session=s)
    assert c.app_info()["appVersion"] == "0.106.0" and c.calls == 1
    m, url, kw = s.calls[0]
    assert (m, url) == ("GET", "http://x:8080/etapi/app-info") and kw["headers"]["Authorization"] == "tok" and kw["timeout"] == 10.0


def test_search_params_and_create_note():
    s = Session([Resp(200, {"results": [{"noteId": "a", "title": "A"}]}),
                 Resp(201, {"note": {"noteId": "n"}, "branch": {"branchId": "b"}})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.search('#tinkertuneType=song #identity="isrc:X"', ancestor="lib", fast=True) == [{"noteId": "a", "title": "A"}]
    assert s.calls[0][2]["params"] == {"search": '#tinkertuneType=song #identity="isrc:X"', "ancestorNoteId": "lib",
                                      "includeArchivedNotes": "true", "fastSearch": "true"}
    note, branch = c.create_note("p", "T", "text", "<p>x</p>")
    assert note["noteId"] == "n" and branch["branchId"] == "b"
    assert s.calls[1][2]["json"] == {"parentNoteId": "p", "title": "T", "type": "text", "content": "<p>x</p>"}


def test_put_content_is_text_plain():
    s = Session([Resp(204)])
    EtapiClient("http://x/etapi", "t", session=s).put_content("n", "hello")
    m, url, kw = s.calls[0]
    assert (m, url) == ("PUT", "http://x/etapi/notes/n/content") and kw["data"] == b"hello" and kw["headers"]["Content-Type"] == "text/plain"


def test_errors():
    s = Session([Resp(404, {"status": 404, "code": "NOTE_NOT_FOUND", "message": "nope"})])
    with pytest.raises(EtapiError) as e:
        EtapiClient("http://x/etapi", "t", session=s).get_note("zz")
    assert e.value.status == 404 and "NOTE_NOT_FOUND" in str(e.value)
    s = Session([requests.ConnectionError("refused")])
    with pytest.raises(BackendUnreachable):
        EtapiClient("http://x/etapi", "t", session=s).app_info()
    s = Session([requests.Timeout("slow")])
    with pytest.raises(BackendUnreachable):
        EtapiClient("http://x/etapi", "t", session=s).app_info()


def test_parse_version():
    assert parse_version("0.106.0") == (0, 106, 0) and parse_version("0.104.0-beta") == (0, 104, 0)
    assert parse_version("garbage") == (0,)


def test_read_token(tmp_path):
    p = tmp_path / "tok"
    with pytest.raises(UsageError):
        read_token(str(p))
    p.write_text("  secret \n")
    assert read_token(str(p)) == "secret"
    p.write_text("\n")
    with pytest.raises(UsageError):
        read_token(str(p))
