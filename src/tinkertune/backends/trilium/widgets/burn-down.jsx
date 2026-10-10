import { useEffect, useState } from "preact/hooks";

const TIERS = ["A", "B", "C", "D"];
const STATES = ["missing", "sourced", "acquired", "imported", "playable", "unavailable"];
// __TINKERTUNE_LIBRARY_ID__ is replaced with this library's note id at write time
// (views._rendered_jsx) — without it this query would aggregate every song-type
// note across every TinkerTune library in this Trilium instance, not just this one.
const QUERY = "#tinkertuneType=song #identity note.ancestors.noteId = '__TINKERTUNE_LIBRARY_ID__'";

export default function BurnDown() {
    const [rows, setRows] = useState(null);
    const [error, setError] = useState(null);
    useEffect(() => {
        api.searchForNotes(QUERY).then(notes => {
            const counts = {};
            for (const t of TIERS) counts[t] = Object.fromEntries(STATES.map(s => [s, 0]));
            for (const n of notes) {
                const tier = n.getLabelValue("tier"); const status = n.getLabelValue("status") || "missing";
                if (counts[tier] && counts[tier][status] !== undefined) counts[tier][status]++;
            }
            setRows(counts);
        }).catch(e => setError(e && e.message ? e.message : String(e)));
    }, []);
    if (error) return <p>Burn-down failed to load: {error}</p>;
    if (!rows) return <p>Loading burn-down…</p>;
    const total = s => TIERS.reduce((a, t) => a + rows[t][s], 0);
    return (
        <table class="table table-sm">
            <thead><tr><th>Tier</th>{STATES.map(s => <th>{s}</th>)}</tr></thead>
            <tbody>
                {TIERS.map(t => <tr><td>{t}</td>{STATES.map(s => <td>{rows[t][s]}</td>)}</tr>)}
                <tr><th>all</th>{STATES.map(s => <th>{total(s)}</th>)}</tr>
            </tbody>
        </table>
    );
}
