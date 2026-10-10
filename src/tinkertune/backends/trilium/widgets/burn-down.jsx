import { useEffect, useState } from "preact/hooks";

const TIERS = ["A", "B", "C", "D"];
const STATES = ["missing", "sourced", "acquired", "imported", "playable", "unavailable"];

export default function BurnDown() {
    const [rows, setRows] = useState(null);
    useEffect(() => {
        api.searchForNotes("#tinkertuneType=song #identity").then(notes => {
            const counts = {};
            for (const t of TIERS) counts[t] = Object.fromEntries(STATES.map(s => [s, 0]));
            for (const n of notes) {
                const tier = n.getLabelValue("tier"); const status = n.getLabelValue("status") || "missing";
                if (counts[tier] && counts[tier][status] !== undefined) counts[tier][status]++;
            }
            setRows(counts);
        });
    }, []);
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
