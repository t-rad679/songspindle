import { useEffect, useState } from "preact/hooks";

const ORDER = { A: 0, B: 1, C: 2, D: 3 };
// __TINKERTUNE_LIBRARY_ID__ is replaced with this library's note id at write time
// (views._rendered_jsx) — without it this query would aggregate every song-type
// note across every TinkerTune library in this Trilium instance, not just this one.
const QUERY = "#tinkertuneType=song #identity #status=missing #!exclude note.ancestors.noteId = '__TINKERTUNE_LIBRARY_ID__'";

export default function NextUp() {
    const [songs, setSongs] = useState(null);
    const [error, setError] = useState(null);
    useEffect(() => {
        api.searchForNotes(QUERY).then(notes => {
            const rows = notes.map(n => ({
                id: n.noteId, title: n.title, tier: n.getLabelValue("tier") || "D",
                score: Number(n.getLabelValue("score") || 0), isrc: n.getLabelValue("isrc") || "~",
                artists: (n.getLabelValues("artistNames") || []).join(", ")
            }));
            rows.sort((a, b) => (ORDER[a.tier] - ORDER[b.tier]) || (b.score - a.score) || a.isrc.localeCompare(b.isrc));
            setSongs(rows.slice(0, 15));
        }).catch(e => setError(e && e.message ? e.message : String(e)));
    }, []);
    if (error) return <p>Next up failed to load: {error}</p>;
    if (!songs) return <p>Loading queue…</p>;
    if (!songs.length) return <p>Nothing missing. Run <code>tinkertune sync</code> after a fetch.</p>;
    return (
        <ol>
            {songs.map(s => <li><b>{s.tier} {s.score}</b> <a href={`#root/${s.id}`}>{s.title}</a> <small>{s.artists}</small></li>)}
        </ol>
    );
}
