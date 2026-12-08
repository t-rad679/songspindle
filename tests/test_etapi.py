import json
import pytest
import requests
from songspindle.backends.trilium.etapi import EtapiClient, EtapiError, parse_version, read_token
from songspindle.errors import BackendUnreachable, UsageError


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
    assert c.search('#songspindleType=song #identity="isrc:X"', ancestor="lib", fast=True) == [{"noteId": "a", "title": "A"}]
    assert s.calls[0][2]["params"] == {"search": '#songspindleType=song #identity="isrc:X"', "ancestorNoteId": "lib",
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
    c = EtapiClient("http://x/etapi", "t", session=s)
    with pytest.raises(BackendUnreachable):
        c.app_info()
    assert c.calls == 1  # a transport failure still counts (spec §14 timing depends on this)
    s = Session([requests.Timeout("slow")])
    c = EtapiClient("http://x/etapi", "t", session=s)
    with pytest.raises(BackendUnreachable):
        c.app_info()
    assert c.calls == 1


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


# ── wire-format coverage for the remaining methods (fix round 1) ──

def test_get_note_returns_attributes_unfiltered():
    # note.getAttributes() includes inherited and template attributes (plan decision 1,
    # verified ETAPI fact #2) — filtering to owned-only by attribute.noteId == note.noteId is
    # deliberately the CALLER's job (Task 10's TriliumBackend), not this client's. This test
    # pins that division of labour: the client must pass the attributes list through untouched,
    # including ones whose noteId differs from the note's own.
    note_body = {
        "noteId": "n",
        "title": "A Song",
        "type": "text",
        "mime": "text/html",
        "attributes": [
            {"attributeId": "a1", "noteId": "n", "type": "label", "name": "songspindleType", "value": "song"},
            {"attributeId": "a2", "noteId": "template-note", "type": "label", "name": "inheritedLabel", "value": "x"},
            {"attributeId": "a3", "noteId": "ancestor-note", "type": "relation", "name": "template", "value": "template-note"},
        ],
        "parentNoteIds": ["p"],
        "childNoteIds": ["c1", "c2"],
        "parentBranchIds": ["b1"],
    }
    s = Session([Resp(200, note_body)])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    r = c.get_note("n")
    assert r == note_body
    assert len(r["attributes"]) == 3
    assert {a["noteId"] for a in r["attributes"]} == {"n", "template-note", "ancestor-note"}
    m, url, kw = s.calls[0]
    assert (m, url) == ("GET", "http://x/etapi/notes/n")
    assert kw["headers"]["Authorization"] == "tok"


def test_get_content():
    s = Session([Resp(200, text="hello content")])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.get_content("n") == "hello content"
    m, url, kw = s.calls[0]
    assert (m, url) == ("GET", "http://x/etapi/notes/n/content")
    assert kw["headers"]["Authorization"] == "tok"


def test_patch_note():
    s = Session([Resp(200, {"noteId": "n", "title": "New"})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.patch_note("n", title="New") == {"noteId": "n", "title": "New"}
    m, url, kw = s.calls[0]
    assert (m, url) == ("PATCH", "http://x/etapi/notes/n")
    assert kw["json"] == {"title": "New"}


def test_delete_note():
    s = Session([Resp(204)])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.delete_note("n") is None
    m, url, kw = s.calls[0]
    assert (m, url) == ("DELETE", "http://x/etapi/notes/n")


def test_create_attribute():
    s = Session([Resp(201, {"attributeId": "attr1"})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.create_attribute("n", "label", "songspindleType", value="song") == {"attributeId": "attr1"}
    m, url, kw = s.calls[0]
    assert (m, url) == ("POST", "http://x/etapi/attributes")
    assert kw["json"] == {"noteId": "n", "type": "label", "name": "songspindleType", "value": "song", "isInheritable": False}


def test_patch_attribute_value_only():
    s = Session([Resp(200, {"attributeId": "attr1", "value": "new"})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.patch_attribute("attr1", value="new") == {"attributeId": "attr1", "value": "new"}
    m, url, kw = s.calls[0]
    assert (m, url) == ("PATCH", "http://x/etapi/attributes/attr1")
    # exact equality, not containment: must send ONLY value — never type/name (a relation's value
    # cannot be patched, so changing one is delete + create, composed by the backend, not this client)
    assert kw["json"] == {"value": "new"}


def test_delete_attribute():
    s = Session([Resp(204)])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.delete_attribute("attr1") is None
    m, url, kw = s.calls[0]
    assert (m, url) == ("DELETE", "http://x/etapi/attributes/attr1")


def test_create_branch():
    s = Session([Resp(201, {"branchId": "b1"})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.create_branch("n", "p") == {"branchId": "b1"}
    m, url, kw = s.calls[0]
    assert (m, url) == ("POST", "http://x/etapi/branches")
    assert kw["json"] == {"noteId": "n", "parentNoteId": "p"}


def test_get_branch():
    s = Session([Resp(200, {"branchId": "b1", "noteId": "n"})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.get_branch("b1") == {"branchId": "b1", "noteId": "n"}
    m, url, kw = s.calls[0]
    assert (m, url) == ("GET", "http://x/etapi/branches/b1")


def test_patch_branch():
    s = Session([Resp(200, {"branchId": "b1", "notePosition": 5})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.patch_branch("b1", notePosition=5) == {"branchId": "b1", "notePosition": 5}
    m, url, kw = s.calls[0]
    assert (m, url) == ("PATCH", "http://x/etapi/branches/b1")
    assert kw["json"] == {"notePosition": 5}


def test_delete_branch():
    s = Session([Resp(204)])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    assert c.delete_branch("b1") is None
    m, url, kw = s.calls[0]
    assert (m, url) == ("DELETE", "http://x/etapi/branches/b1")


# ── fix round 1, finding 6: auth/server failures map to BackendUnreachable, not a
# bare EtapiError that would surface as exit 1 "internal error" ──

@pytest.mark.parametrize("status", [401, 403, 500, 503])
def test_auth_and_server_errors_are_backend_unreachable(status):
    s = Session([Resp(status, {"status": status, "code": "X", "message": "nope"})])
    c = EtapiClient("http://x/etapi", "bad-token", session=s)
    with pytest.raises(BackendUnreachable):
        c.app_info()


def test_404_is_still_a_plain_etapi_error():
    # The existing 404 → NoLibraryError mapping lives in backend.py, not here — this
    # client must keep raising EtapiError for it, not escalate it too.
    s = Session([Resp(404, {"status": 404, "code": "NOTE_NOT_FOUND", "message": "nope"})])
    c = EtapiClient("http://x/etapi", "tok", session=s)
    with pytest.raises(EtapiError):
        c.get_note("zz")
