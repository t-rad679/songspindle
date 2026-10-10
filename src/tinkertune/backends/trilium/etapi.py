"""Thin ETAPI client over `requests` (plan decision 1). Eleven endpoints, one method each,
every call counted so the timing test can report ETAPI volume."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import requests

from tinkertune.errors import BackendUnreachable, UsageError


class EtapiError(Exception):
    def __init__(self, status: int, body: Any):
        self.status, self.body = status, body
        super().__init__(f"ETAPI {status}: {body}")


def parse_version(s: str | None) -> tuple[int, ...]:
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", s or "")
    return tuple(int(x) for x in m.groups()) if m else (0,)


def read_token(path: str | None) -> str:
    """Read the ETAPI token from `path`. On every path that reaches this function,
    `path` is `TINKERTUNE.md`'s `etapi_token_file` (Ruling 72): a step 1/2
    (flag/marker) selection resolves a token no other way, and a step 3
    (default-probe) selection never calls this at all — `registry.make_backend`
    already has a token from the probe (`$TINKERTUNE_ETAPI_TOKEN` or the default
    token file) before `read_token` would run. So a missing `path` here always
    means "the marker doesn't name a token file", never "the environment variable
    isn't set" — §3 scopes that env var to the probe path, and telling an owner
    who already has a marker to set it would not fix anything."""
    if not path:
        raise UsageError("no ETAPI token: TINKERTUNE.md has no etapi_token_file; "
                         "add `etapi_token_file: <path>` there, pointing at a file that holds the token")
    p = Path(path).expanduser()
    if not p.is_file():
        raise UsageError(f"ETAPI token file {p} does not exist; create a token in Trilium (Options → ETAPI) and store it there")
    tok = p.read_text(encoding="utf-8").strip()
    if not tok:
        raise UsageError(f"ETAPI token file {p} is empty")
    return tok


class EtapiClient:
    def __init__(self, base_url: str, token: str, timeout: float = 10.0, session: Any | None = None):
        self.base = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = session or requests.Session()
        self.calls = 0

    def _req(self, method: str, path: str, *, params: dict | None = None, json: Any = None, data: bytes | None = None,
             content_type: str | None = None, expect_json: bool = True) -> Any:
        headers = {"Authorization": self.token}
        if content_type:
            headers["Content-Type"] = content_type
        self.calls += 1
        try:
            r = self.session.request(method, f"{self.base}{path}", headers=headers, params=params, json=json, data=data, timeout=self.timeout)
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise BackendUnreachable(f"Trilium is unreachable at {self.base}: {exc}") from exc
        if r.status_code >= 400:
            try:
                body = r.json()
            except ValueError:
                body = r.text
            # Fix round 1, finding 6: a revoked/wrong token (401), a token lacking
            # permission (403), or a Trilium-side failure (5xx) is the backend being
            # unreachable in every sense that matters to the caller — not a usage
            # mistake about a specific note/attribute, which is what the rest of this
            # client's 4xx errors are. §10 gives that exit 6; interface.py's `open()`
            # names auth explicitly; §12 has skills ask the owner on exit 6, and a
            # stale ETAPI token is the single likeliest real-world cause — this is the
            # layer that knows the status code, so the mapping belongs here, not in
            # every caller. The 404 → `NoLibraryError` mapping stays in backend.py;
            # leave it.
            if r.status_code in (401, 403) or r.status_code >= 500:
                raise BackendUnreachable(f"Trilium at {self.base} returned {r.status_code} for {method} {path}: {body}")
            raise EtapiError(r.status_code, body)
        if r.status_code == 204 or not expect_json:
            return r.text if not expect_json else None
        return r.json()

    # ── instance ──
    def app_info(self) -> dict:
        return self._req("GET", "/app-info")

    # ── notes ──
    def get_note(self, note_id: str) -> dict:
        return self._req("GET", f"/notes/{note_id}")

    def get_content(self, note_id: str) -> str:
        return self._req("GET", f"/notes/{note_id}/content", expect_json=False)

    def put_content(self, note_id: str, text: str) -> None:
        self._req("PUT", f"/notes/{note_id}/content", data=text.encode("utf-8"), content_type="text/plain", expect_json=False)

    def create_note(self, parent_id: str, title: str, type_: str, content: str = "", mime: str | None = None,
                    position: int | None = None, is_expanded: bool | None = None) -> tuple[dict, dict]:
        body: dict[str, Any] = {"parentNoteId": parent_id, "title": title, "type": type_, "content": content}
        if mime:
            body["mime"] = mime
        if position is not None:
            body["notePosition"] = position
        if is_expanded is not None:
            body["isExpanded"] = is_expanded
        r = self._req("POST", "/create-note", json=body)
        return r["note"], r["branch"]

    def patch_note(self, note_id: str, **fields: Any) -> dict:
        return self._req("PATCH", f"/notes/{note_id}", json=fields)

    def delete_note(self, note_id: str) -> None:
        # Test teardown only — TriliumBackend (Task 10) never calls this.
        self._req("DELETE", f"/notes/{note_id}", expect_json=False)

    def search(self, query: str, ancestor: str | None = None, include_archived: bool = True, fast: bool = False,
               limit: int | None = None) -> list[dict]:
        params: dict[str, Any] = {"search": query}
        if ancestor:
            params["ancestorNoteId"] = ancestor
        if include_archived:
            params["includeArchivedNotes"] = "true"
        if fast:
            params["fastSearch"] = "true"
        if limit is not None:
            params["limit"] = limit
        return list(self._req("GET", "/notes", params=params)["results"])

    # ── attributes ──
    def create_attribute(self, note_id: str, type_: str, name: str, value: str = "", inheritable: bool = False,
                         position: int | None = None) -> dict:
        body: dict[str, Any] = {"noteId": note_id, "type": type_, "name": name, "value": value, "isInheritable": inheritable}
        if position is not None:
            body["position"] = position
        return self._req("POST", "/attributes", json=body)

    def patch_attribute(self, attribute_id: str, value: str | None = None, position: int | None = None) -> dict:
        body: dict[str, Any] = {}
        if value is not None:
            body["value"] = value
        if position is not None:
            body["position"] = position
        return self._req("PATCH", f"/attributes/{attribute_id}", json=body)

    def delete_attribute(self, attribute_id: str) -> None:
        self._req("DELETE", f"/attributes/{attribute_id}", expect_json=False)

    # ── branches ──
    def create_branch(self, note_id: str, parent_id: str, position: int | None = None, is_expanded: bool | None = None) -> dict:
        body: dict[str, Any] = {"noteId": note_id, "parentNoteId": parent_id}
        if position is not None:
            body["notePosition"] = position
        if is_expanded is not None:
            body["isExpanded"] = is_expanded
        return self._req("POST", "/branches", json=body)

    def get_branch(self, branch_id: str) -> dict:
        return self._req("GET", f"/branches/{branch_id}")

    def patch_branch(self, branch_id: str, **fields: Any) -> dict:
        return self._req("PATCH", f"/branches/{branch_id}", json=fields)

    def delete_branch(self, branch_id: str) -> None:
        self._req("DELETE", f"/branches/{branch_id}", expect_json=False)
