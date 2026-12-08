"""Load every snapshot the configured pairs and the discovery manifest name (Cycle 2 §7.2,
§10): shared by validate (reports what is missing) and prune (refuses on what is missing)."""
from __future__ import annotations

from songspindle.config.records import ContainerRef, LibraryConfig, wanted_containers
from songspindle.core.diff import ContainerSnap, load_container
from songspindle.core.records import Record, container_identity
from songspindle.errors import UsageError
from songspindle.providers.fetch import read_manifest
from songspindle.state.paths import StatePaths


def load_all_snapshots(paths: StatePaths, config: LibraryConfig, source_containers: list[Record]) -> tuple[list[ContainerSnap], frozenset[str] | None, list[str]]:
    snaps: list[ContainerSnap] = []
    seen: set[str] = set()
    missing: list[str] = []
    manifest_ids: frozenset[str] | None = None

    def take(ref: ContainerRef, role: str, tags=(), is_pair_source=False) -> None:
        # R29: the notation has exactly one definition, so this dedup/missing key must be
        # noun-ful too, even though no provider in the current configuration serves both a
        # source and a library role (`roles` on `ProviderConfig` is per-provider) — a
        # provider that did would otherwise collide here.
        ident = container_identity(ref.provider.name, ref.noun, ref.container_id)
        if ident in seen:
            return
        # Final review M3: mark the identity seen BEFORE the load, so a container two pairs
        # share whose snapshot file is absent is reported once, not once per pair.
        seen.add(ident)
        try:
            snaps.append(load_container(paths, ref, role, tags, is_pair_source))
        except UsageError:
            missing.append(ident)

    for pair in config.enabled_pairs():
        for w in wanted_containers(config, pair, source_containers):
            take(w.ref, "source", w.tag_values, w.is_pair_source)
        take(pair.library, "library")
        manifest = read_manifest(paths, pair.library.provider.name)
        if manifest is not None:
            ids = frozenset(str(c["id"]) for c in manifest["crates"])
            manifest_ids = (manifest_ids or frozenset()) | ids
            for cid in sorted(ids, key=lambda v: (0, int(v)) if v.isdigit() else (1, v)):
                take(ContainerRef(pair.library.provider, "crate", cid), "library")
    return snaps, manifest_ids, missing
