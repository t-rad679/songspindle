import { useEffect, useState } from "preact/hooks";

// __TINKERTUNE_LIBRARY_ID__ is replaced with this library's note id at write time
// (views._rendered_jsx) — without it this query would aggregate every album-type
// note across every TinkerTune library in this Trilium instance, not just this one.
const QUERY = "#tinkertuneType=album #identity #queuedTracks>=2 note.ancestors.noteId = '__TINKERTUNE_LIBRARY_ID__'";

export default function Bundles() {
    const [albums, setAlbums] = useState(null);
    const [error, setError] = useState(null);
    useEffect(() => {
        api.searchForNotes(QUERY).then(notes => {
            const rows = notes.map(n => ({ id: n.noteId, name: n.getLabelValue("albumName") || n.title,
                                           queued: Number(n.getLabelValue("queuedTracks") || 0), known: Number(n.getLabelValue("knownTracks") || 0) }));
            rows.sort((a, b) => b.queued - a.queued || a.name.localeCompare(b.name));
            setAlbums(rows.slice(0, 15));
        }).catch(e => setError(e && e.message ? e.message : String(e)));
    }, []);
    if (error) return <p>Bundles failed to load: {error}</p>;
    if (!albums) return <p>Loading bundles…</p>;
    if (!albums.length) return <p>No release covers more than one queued track.</p>;
    return (
        <table class="table table-sm">
            <thead><tr><th>Queued</th><th>Release</th><th>Known tracks</th></tr></thead>
            <tbody>{albums.map(a => <tr><td>{a.queued}</td><td><a href={`#root/${a.id}`}>{a.name}</a></td><td>{a.known}</td></tr>)}</tbody>
        </table>
    );
}
