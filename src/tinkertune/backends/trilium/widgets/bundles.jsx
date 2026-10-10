import { useEffect, useState } from "preact/hooks";

export default function Bundles() {
    const [albums, setAlbums] = useState(null);
    useEffect(() => {
        api.searchForNotes("#tinkertuneType=album #identity #queuedTracks>=2").then(notes => {
            const rows = notes.map(n => ({ id: n.noteId, name: n.getLabelValue("albumName") || n.title,
                                           queued: Number(n.getLabelValue("queuedTracks") || 0), known: Number(n.getLabelValue("knownTracks") || 0) }));
            rows.sort((a, b) => b.queued - a.queued || a.name.localeCompare(b.name));
            setAlbums(rows.slice(0, 15));
        });
    }, []);
    if (!albums) return <p>Loading bundles…</p>;
    if (!albums.length) return <p>No release covers more than one queued track.</p>;
    return (
        <table class="table table-sm">
            <thead><tr><th>Queued</th><th>Release</th><th>Known tracks</th></tr></thead>
            <tbody>{albums.map(a => <tr><td>{a.queued}</td><td><a href={`#root/${a.id}`}>{a.name}</a></td><td>{a.known}</td></tr>)}</tbody>
        </table>
    );
}
