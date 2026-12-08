"""System-rendered content (§5.1, §5.3): the Sync details note, the creation-time body, the dashboard text widgets.
Trilium text notes are HTML; the Fake stores the same string."""
from __future__ import annotations

import html
import json
import re
from typing import TYPE_CHECKING, Any

from songspindle.core.normalize import display_title

if TYPE_CHECKING:  # pragma: no cover
    from songspindle.core.report import SyncReport

_LABELS = {"top_tracks": "top tracks", "artist_affinity": "artist affinity", "saved": "saved", "recently_played": "recently played",
           "container_recency": "container recency"}


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _e_code(v: Any) -> str:
    # Only `&` and `<` are escaped — `>` is legal, unescaped HTML text content, and the
    # criteria renderer emits `>=`, so a full `html.escape()` here would turn readable
    # criteria syntax (`bpm >= 140`) into `bpm &gt;= 140`. `<` still must be escaped: a
    # criteria string containing it (`bpm < 120`, `in:"World <Bass>"`) would otherwise be
    # parsed as a start tag and swallow the rest of the cell's content.
    return ("" if v is None else str(v)).replace("&", "&amp;").replace("<", "&lt;")


def first_artist(entry: dict[str, Any]) -> str:
    arts = entry.get("artists") or []
    return (arts[0].get("name") if arts else "") or "Unknown"


def song_title(entry: dict[str, Any]) -> str:
    return f"{first_artist(entry)} - {display_title(entry.get('title') or 'Untitled')}"


def album_title(name: str, artists: list[str]) -> str:
    return f"{', '.join(artists) or 'Unknown'} - {name}"


def song_body_html(entry: dict[str, Any]) -> str:
    """Written once at creation, never again (§6.1)."""
    direction = (entry.get("direction") or "").replace("_", "-")
    return f"<h1>{_e(song_title(entry))}</h1><p>{_e(entry.get('title'))} · {direction or 'unknown'}. Notes below are yours; the tool never edits this note's body.</p>"


def signal_table(score: dict[str, Any] | None) -> str:
    if not score:
        return ""
    rows = []
    for name, sig in (score.get("signals") or {}).items():
        fired = "yes" if sig.get("fired") else "no"
        if name == "top_tracks" and sig.get("fired"):
            detail = f"#{sig.get('best_rank')} {sig.get('best_range')}"
        elif name == "artist_affinity" and sig.get("fired"):
            detail = f"{sig.get('artist')} ({sig.get('library_count')} in library)"
        elif name == "container_recency" and sig.get("fired"):
            detail = f"p{int(round((sig.get('percentile') or 0) * 100))}"
        else:
            detail = "—"
        rows.append(f"<tr><td>{_e(_LABELS.get(name, name))}</td><td>{fired}</td><td>{_e(detail)}</td><td>{_e(sig.get('points', 0))}</td></tr>")
    return "<table><thead><tr><th>signal</th><th>fired</th><th>detail</th><th>pts</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"


def sources_table(links: list[dict[str, Any]]) -> str:
    entries = [l for l in links if isinstance(l, dict)]
    cands = [l for l in entries if l.get("status") == "candidate"]
    rejected = [l for l in entries if l.get("status") == "rejected"]
    out = []
    if cands:
        out.append(f"<h3>Sources — {len(cands)} candidate{'s' if len(cands) != 1 else ''}</h3>")
        out.append("<table><thead><tr><th></th><th>buy from</th><th>scope</th><th>price</th><th>formats</th><th>trust</th><th>quality</th></tr></thead><tbody>")
        for i, l in enumerate(cands, start=1):
            label = l.get("release_title") or l.get("source_type") or l.get("url")
            reason = str(l.get("unverified_reason") or "").strip()
            flag = f"<br><small>unverified: {_e(reason)}</small>" if reason else ""          # R32 D8
            out.append(f"<tr><td>{'<b>1</b>' if i == 1 else i}</td><td><a href=\"{_e(l.get('url'))}\">{_e(label)}</a>{flag}</td>"
                       f"<td>{_e(l.get('release_scope'))} · {_e(l.get('source_type'))}</td><td>{_e(l.get('price'))}</td>"
                       f"<td>{_e(' '.join(l.get('formats') or []))}</td><td>{_e(l.get('trust'))}</td><td>{_e(l.get('quality'))}</td></tr>")
        out.append("</tbody></table>")
        notes = [(i, l.get("note")) for i, l in enumerate(cands, start=1) if (l.get("note") or "").strip()]
        if notes:
            out.append("<ol>" + "".join(f"<li>{_e(n)}</li>" for _, n in notes) + "</ol>")
    if rejected:
        out.append(f"<p><b>Rejected ({len(rejected)})</b> — kept so they are not re-proposed</p><ul>")
        for l in rejected:
            label = l.get("release_title") or l.get("source_type") or l.get("url")
            out.append(f"<li><s><a href=\"{_e(l.get('url'))}\">{_e(label)}</a></s> — {_e(l.get('rejected_reason') or 'no reason recorded')}</li>")
        out.append("</ul>")
    return "".join(out)


def sync_details_html(entry: dict[str, Any], links: list[dict[str, Any]], validate_flagged: bool) -> str:
    score = entry.get("score")
    direction = (entry.get("direction") or "").replace("_", "-")
    parts = []
    if score:
        head = f"<b>Tier {_e(score['tier'])}</b> · score {_e(score['score'])} · {direction}"
        if entry.get("added_at"):
            head += f" · added {_e(entry['added_at'][:10])}"
        parts.append(f"<p>{head}</p>" + signal_table(score))
    else:
        recs = entry.get("library_records") or []
        fts = sorted({(r.get("filetype") or "?").upper() for r in recs})
        parts.append(f"<p><b>In library</b> · {direction} · {len(recs)} row(s) · {_e(' / '.join(fts) or '—')}</p>")
    if entry.get("wanted_in"):
        parts.append("<p>wanted in: " + ", ".join(_e(c) for c in entry["wanted_in"]) + (f" · tags: {_e(', '.join(entry.get('tags') or []))}" if entry.get("tags") else "") + "</p>")
    if entry.get("via"):
        parts.append(f"<p>match evidence: {_e(entry['via'])} → library rows {_e(', '.join(entry.get('library_item_ids') or []))}</p>")
    if validate_flagged:
        parts.append("<p><b>validate</b> reported a finding on this note; see the Validation findings widget.</p>")
    src = sources_table(links)
    if src:
        parts.append(src)
    return "".join(parts)


def last_sync_html(report: "SyncReport") -> str:
    lines = [f"<li>{_e(k)}: {_e(v)}</li>" for k, v in sorted(report.counts.items())]
    return f"<p>Last sync: {_e(report.stamp)}{' (dry run)' if report.dry_run else ''}</p><ul>{''.join(lines)}</ul>"


def validation_html(findings: list[dict[str, Any]]) -> str:
    if not findings:
        return "<p>No findings.</p>"
    items = "".join(f"<li>{_e(f.get('ref') or f.get('path'))}: [{_e(f.get('check'))}] {_e(f.get('message'))}</li>" for f in findings[:200])
    more = f"<p>… and {len(findings) - 200} more</p>" if len(findings) > 200 else ""
    return f"<p>{len(findings)} finding(s)</p><ul>{items}</ul>{more}"


# ── dashboard widgets derived from records (out-of-band fix KMnwA76udYNE) ──
# Written by `sync` and `setup --refresh-views` through `SetSystemNote`, which compares
# before writing: the HTML must be byte-identical for identical records. Every
# collection below is sorted by `core/status.py`; nothing here reads a clock.
from songspindle.core import status as ST                      # noqa: E402
from songspindle.core.records import Record                    # noqa: E402
from songspindle.core.state_machine import STATES              # noqa: E402


def _note_link(r: Record | None, text: Any) -> str:
    if r is None or not r.note_id:
        return _e(text)
    return f'<a href="#root/{_e(r.note_id)}">{_e(text)}</a>'


def burn_down_html(songs: list[Record]) -> str:
    rows = ST.burn_down(songs)
    head = "".join(f"<th>{_e(s)}</th>" for s in STATES)
    body = "".join(f"<tr><td>{t}</td>" + "".join(f"<td>{rows[t][s]}</td>" for s in STATES) + "</tr>" for t in ST.TIERS)
    total = "<tr><th>all</th>" + "".join(f"<th>{sum(rows[t][s] for t in ST.TIERS)}</th>" for s in STATES) + "</tr>"
    return f"<table><thead><tr><th>Tier</th>{head}</tr></thead><tbody>{body}{total}</tbody></table>"


def next_up_html(songs: list[Record], limit: int = 15) -> str:
    q = ST.next_up(songs, limit)
    if not q:
        return "<p>Nothing missing. Run <code>songspindle sync</code> after a fetch.</p>"
    items = "".join(f"<li><b>{_e(s.attributes.get('tier') or 'D')} {_e(s.attributes.get('score'))}</b> {_note_link(s, s.title)} "
                    f"<small>{_e(', '.join(s.attributes.get('artistNames') or []))}</small></li>" for s in q)
    return f"<ol>{items}</ol>"


def crates_html(rules: list[Record], containers: list[Record]) -> str:
    """Cycle 2 §8: every generated crate grouped by rule — name, criteria summary, members,
    missing — as of the last `crates apply` (the counts are historical, §3.1)."""
    by_rule: dict[str, list[Record]] = {}
    for c in containers:
        if c.memberships.generated_by is not None:
            by_rule.setdefault(c.memberships.generated_by.identity, []).append(c)
    rules_by_id = {r.identity: r for r in rules}
    if not by_rule:
        return "<p>No generated crates. Add a Crate Rule under SONGSPINDLE/Crate Rules and run <code>songspindle crates apply</code>.</p>"
    rows = []
    for rule_id in sorted(by_rule, key=str.casefold):
        r = rules_by_id.get(rule_id)
        a = r.attributes if r else {}
        summary = a.get("criteria") or ""
        if a.get("family"):
            summary = (summary + " AND " if summary else "") + f"{a['family']} over {a.get('tagPrefix') or '?'} (sizes {a.get('minSize') or 1}..{a.get('maxSize') or '?'})"
        rows.append(f"<tr><th colspan=\"2\">{_note_link(r, rule_id)}</th><td>{_e(a.get('members', ''))}</td><td>{_e(a.get('missing', ''))}</td></tr>")
        for c in sorted(by_rule[rule_id], key=lambda c: str(c.attributes.get("containerName") or c.title).casefold()):
            # Criteria syntax (`bpm >= 140`) is rendered through `_e_code`, not `_e` — the
            # grammar's own `>=` must stay readable, but `&`/`<` are still escaped so a
            # criteria string containing `<` cannot break the note's markup.
            rows.append(f"<tr><td>{_note_link(c, c.attributes.get('containerName') or c.title)}</td><td><code>{_e_code(summary)}</code></td>"
                        f"<td>{_e(c.attributes.get('members', ''))}</td><td>{_e(c.attributes.get('missing', ''))}</td></tr>")
    return ("<table><thead><tr><th>Crate</th><th>Criteria</th><th>Members</th><th>Missing</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>")


def bundles_html(albums: list[Record], songs: list[Record], limit: int = 15) -> str:
    groups = ST.bundles(albums, songs)[:limit]
    if not groups:
        return "<p>No release covers more than one queued track.</p>"
    by_id = {a.identity: a for a in albums}
    rows = "".join(f"<tr><td>{g['queued']}</td><td>{_note_link(by_id.get(g['identity']), g['album'] or g['title'])}</td>"
                   f"<td>{_e((by_id[g['identity']].attributes.get('knownTracks')) if g['identity'] in by_id else '')}</td></tr>" for g in groups)
    return f"<table><thead><tr><th>Queued</th><th>Release</th><th>Known tracks</th></tr></thead><tbody>{rows}</tbody></table>"


# ── the Sources dashboard (design 2026-10-20) ──
# The view note is a `code` note of mime text/html under a `render` note. `sync` writes
# this whole string through `SetSystemNote`, which compares before writing, so identical
# records must produce identical bytes: the model is sorted throughout and the JSON is
# dumped with sorted keys. The script child renders everything from the data block; the
# only static markup is a boot line (replaced by the script, left standing if it never
# runs) and the empty root the script fills.
# `json` and `re` are imported at the top of this module with the rest of the stdlib.
from songspindle.core.sources import DATA_BLOCK_ID, sources_model   # noqa: E402

_SOURCES_BOOT = ('<p id="tt-boot">Loading the Sources dashboard… If this line stays, the widget script did not run; every '
                 'song\'s <i>Sync details</i> note still lists its sources (Options → Appearance → Show archived notes).</p>')
_DATA_BLOCK = re.compile(r'<script type="application/json" id="' + re.escape(DATA_BLOCK_ID) + r'">(.*?)</script>', re.S)


def _data_block(model: dict[str, Any]) -> str:
    text = json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    # `<`, `>` and `&` can only occur inside JSON strings, where `\uXXXX` is a legal
    # spelling, so a `release_title` of `</script>` cannot close the block early.
    text = text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<script type="application/json" id="{DATA_BLOCK_ID}">{text}</script>'


def sources_dashboard_html(songs: list[Record], albums: list[Record], links_by_song: dict[str, list[dict[str, Any]]]) -> str:
    return _SOURCES_BOOT + _data_block(sources_model(songs, albums, links_by_song)) + '<div id="tt-root"></div>'


def extract_dashboard_data(text: str) -> dict[str, Any]:
    """The model embedded by `sources_dashboard_html`, or ValueError (validate §7 check 4)."""
    m = _DATA_BLOCK.search(text or "")
    if not m:
        raise ValueError(f"no #{DATA_BLOCK_ID} block")
    data = json.loads(m.group(1))
    if not isinstance(data, dict):
        raise ValueError("data block is not a JSON object")
    return data
