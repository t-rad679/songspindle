"""An in-memory ETAPI with the semantics the backend relies on. Not a Trilium; the live suite is."""
from __future__ import annotations

import re
import uuid
from typing import Any

from songspindle.backends.trilium.etapi import EtapiError

_TERM = re.compile(r'#(!?)([A-Za-z][A-Za-z0-9:]*)(?:=("((?:[^"\\]|\\.)*)"|([^\s]+)))?')


class FakeEtapi:
    def __init__(self, version: str = "0.106.0"):
        self.version = version
        self.notes: dict[str, dict] = {}        # noteId → {title, type, mime, content}
        self.attrs: dict[str, dict] = {}        # attributeId → {attributeId, noteId, type, name, value, position, isInheritable}
        self.branches: dict[str, dict] = {}     # branchId → {branchId, noteId, parentNoteId, notePosition, isExpanded}
        self.calls = 0
        self.notes["root"] = {"title": "root", "type": "text", "mime": "text/html", "content": ""}

    # ── helpers ──
    def _id(self) -> str:
        return uuid.uuid4().hex[:12]

    def _parents(self, nid: str) -> list[str]:
        return [b["parentNoteId"] for b in self.branches.values() if b["noteId"] == nid]

    def _children(self, nid: str) -> list[str]:
        return [b["noteId"] for b in sorted(self.branches.values(), key=lambda b: b["notePosition"]) if b["parentNoteId"] == nid]

    def _owned(self, nid: str) -> list[dict]:
        return sorted((a for a in self.attrs.values() if a["noteId"] == nid), key=lambda a: a["position"])

    def _all_attrs(self, nid: str, seen: set[str] | None = None) -> list[dict]:
        seen = seen or set()
        if nid in seen:
            return []
        seen.add(nid)
        out = list(self._owned(nid))
        for a in self._owned(nid):
            if a["type"] == "relation" and a["name"] == "template" and a["value"] in self.notes:
                # Task 11 fix round 1: a template's OWN `template` label (the one that
                # marks it as a template at all) is excluded from what copies down to an
                # instance — every other owned attribute still copies unfiltered. Without
                # this, every instance would itself carry a `template` label and look
                # like a template too. This models one empirical observation against one
                # real Trilium 0.106.0 build (manual `~template` relation creation AND
                # the real `child:template` auto-apply path, both fastSearch true/false
                # — see `docs/TRILIUM.md`'s live checklist and task-11-report.md's
                # fix-round-1 entry), not documented Trilium semantics; a differently
                # built or versioned Trilium could behave differently.
                out.extend(a for a in self._owned(a["value"]) if not (a["type"] == "label" and a["name"] == "template"))
        for p in self._parents(nid):
            out.extend(a for a in self._all_attrs(p, seen) if a["isInheritable"])
        return out

    def _ancestors(self, nid: str) -> set[str]:
        out, stack = set(), [nid]
        while stack:
            for p in self._parents(stack.pop()):
                if p not in out:
                    out.add(p)
                    stack.append(p)
        return out

    def _note(self, nid: str) -> dict:
        if nid not in self.notes:
            raise EtapiError(404, {"code": "NOTE_NOT_FOUND", "message": nid})
        n = self.notes[nid]
        return {"noteId": nid, "title": n["title"], "type": n["type"], "mime": n["mime"], "attributes": self._all_attrs(nid),
                "parentNoteIds": self._parents(nid), "childNoteIds": self._children(nid),
                "parentBranchIds": [b["branchId"] for b in self.branches.values() if b["noteId"] == nid]}

    # ── client surface ──
    def app_info(self) -> dict:
        self.calls += 1
        return {"appVersion": self.version, "dbVersion": 233}

    def get_note(self, nid: str) -> dict:
        self.calls += 1
        return self._note(nid)

    def get_content(self, nid: str) -> str:
        self.calls += 1
        return self._note(nid) and self.notes[nid]["content"]

    def put_content(self, nid: str, text: str) -> None:
        self.calls += 1
        self._note(nid)
        self.notes[nid]["content"] = text

    def create_note(self, parent_id, title, type_, content="", mime=None, position=None, is_expanded=None):
        self.calls += 1
        self._note(parent_id)
        nid = self._id()
        self.notes[nid] = {"title": title, "type": type_, "mime": mime or ("text/html" if type_ == "text" else ""), "content": content}
        branch = self.create_branch(nid, parent_id, position, is_expanded)
        self.calls -= 1
        return self._note(nid), branch

    def patch_note(self, nid, **fields):
        self.calls += 1
        self._note(nid)
        self.notes[nid].update({k: v for k, v in fields.items() if k in ("title", "type", "mime")})
        return self._note(nid)

    def delete_note(self, nid: str) -> None:
        self.calls += 1
        for c in self._children(nid):
            if len(self._parents(c)) == 1:
                self.delete_note(c)
        self.notes.pop(nid, None)
        self.attrs = {k: a for k, a in self.attrs.items() if a["noteId"] != nid}
        self.branches = {k: b for k, b in self.branches.items() if b["noteId"] != nid and b["parentNoteId"] != nid}

    def search(self, query, ancestor=None, include_archived=True, fast=False, limit=None):
        self.calls += 1
        terms = _TERM.findall(query)
        assert terms, f"fake search understands only label terms, got {query!r}"
        out = []
        for nid in self.notes:
            if nid == "root":
                continue
            attrs = self._all_attrs(nid)
            labels = [a for a in attrs if a["type"] == "label"]
            ok = True
            for neg, name, _, quoted, bare in terms:
                want = quoted.replace('\\"', '"').replace("\\\\", "\\") if quoted else bare
                hits = [l for l in labels if l["name"] == name and (want is None or want == "" and not quoted and bare == "" or l["value"] == want)]
                if want is None or (want == "" and not quoted and not bare):
                    hits = [l for l in labels if l["name"] == name]
                if bool(hits) == bool(neg):
                    ok = False
                    break
            if not ok:
                continue
            if ancestor and ancestor not in self._ancestors(nid):
                continue
            if not include_archived and any(l["name"] == "archived" for l in labels):
                continue
            out.append(self._note(nid))
            if limit and len(out) >= limit:
                break
        return out

    def create_attribute(self, note_id, type_, name, value="", inheritable=False, position=None):
        self.calls += 1
        self._note(note_id)
        if type_ == "relation":
            self._note(value)
        aid = self._id()
        pos = position if position is not None else (max([a["position"] for a in self._owned(note_id)] or [0]) + 10)
        self.attrs[aid] = {"attributeId": aid, "noteId": note_id, "type": type_, "name": name, "value": value, "position": pos, "isInheritable": inheritable}
        return dict(self.attrs[aid])

    def patch_attribute(self, aid, value=None, position=None):
        self.calls += 1
        a = self.attrs.get(aid)
        if a is None:
            raise EtapiError(404, {"code": "ATTRIBUTE_NOT_FOUND"})
        if value is not None:
            if a["type"] == "relation":
                raise EtapiError(400, {"code": "PROPERTY_NOT_ALLOWED", "message": "relation value cannot be patched"})
            a["value"] = value
        if position is not None:
            a["position"] = position
        return dict(a)

    def delete_attribute(self, aid):
        self.calls += 1
        self.attrs.pop(aid, None)

    def create_branch(self, note_id, parent_id, position=None, is_expanded=None):
        self.calls += 1
        self._note(note_id); self._note(parent_id)
        for b in self.branches.values():
            if b["noteId"] == note_id and b["parentNoteId"] == parent_id:
                return dict(b)
        bid = self._id()
        pos = position if position is not None else (max([b["notePosition"] for b in self.branches.values() if b["parentNoteId"] == parent_id] or [0]) + 10)
        self.branches[bid] = {"branchId": bid, "noteId": note_id, "parentNoteId": parent_id, "notePosition": pos, "isExpanded": bool(is_expanded)}
        return dict(self.branches[bid])

    def get_branch(self, bid):
        self.calls += 1
        if bid not in self.branches:
            raise EtapiError(404, {"code": "BRANCH_NOT_FOUND"})
        return dict(self.branches[bid])

    def patch_branch(self, bid, **fields):
        self.calls += 1
        self.branches[bid].update({k: v for k, v in fields.items() if k in ("prefix", "notePosition", "isExpanded")})
        return dict(self.branches[bid])

    def delete_branch(self, bid):
        self.calls += 1
        b = self.branches.pop(bid, None)
        if b and not self._parents(b["noteId"]):
            self.delete_note(b["noteId"])
