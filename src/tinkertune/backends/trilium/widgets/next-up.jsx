import { useEffect, useState } from "preact/hooks";

const ORDER = { A: 0, B: 1, C: 2, D: 3 };

export default function NextUp() {
    const [songs, setSongs] = useState(null);
    useEffect(() => {
        api.searchForNotes("#tinkertuneType=song #identity #status=missing #!exclude").then(notes => {
            const rows = notes.map(n => ({
                id: n.noteId, title: n.title, tier: n.getLabelValue("tier") || "D",
                score: Number(n.getLabelValue("score") || 0), isrc: n.getLabelValue("isrc") || "~",
                artists: (n.getLabelValues("artistNames") || []).join(", ")
            }));
            rows.sort((a, b) => (ORDER[a.tier] - ORDER[b.tier]) || (b.score - a.score) || a.isrc.localeCompare(b.isrc));
            setSongs(rows.slice(0, 15));
        });
    }, []);
    if (!songs) return <p>Loading queue…</p>;
    if (!songs.length) return <p>Nothing missing. Run <code>tinkertune sync</code> after a fetch.</p>;
    return (
        <ol>
            {songs.map(s => <li><b>{s.tier} {s.score}</b> <a href={`#root/${s.id}`}>{s.title}</a> <small>{s.artists}</small></li>)}
        </ol>
    );
}
