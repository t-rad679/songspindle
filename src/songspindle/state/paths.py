"""Every local path the command uses (§8): the marker under `root`, state/ and reports/ under `state_root`."""
from __future__ import annotations

from pathlib import Path


class StatePaths:
    def __init__(self, root: Path, state_root: Path | None = None):
        self.root = Path(root)                                       # holds SONGSPINDLE.md
        self.state_root = Path(state_root) if state_root else self.root   # holds state/ and reports/

    @property
    def marker_path(self) -> Path: return self.root / "SONGSPINDLE.md"
    @property
    def state_dir(self) -> Path: return self.state_root / "state"
    @property
    def reports_dir(self) -> Path: return self.state_root / "reports"
    @property
    def index_path(self) -> Path: return self.state_dir / "index.json"
    @property
    def leases_path(self) -> Path: return self.state_dir / "leases.json"
    @property
    def lock_path(self) -> Path: return self.state_dir / ".lock"

    def provider_dir(self, provider: str) -> Path: return self.state_dir / "providers" / provider
    def snapshot_path(self, provider: str, noun: str, container_id: str) -> Path:
        safe = container_id.replace("/", "_").replace("*", "all")
        return self.provider_dir(provider) / "snapshots" / f"{noun}-{safe}.json"
    def signals_dir(self, provider: str) -> Path: return self.provider_dir(provider) / "signals"
    def signal_path(self, provider: str, name: str) -> Path: return self.signals_dir(provider) / f"{name}.json"
    def diff_path(self, pair_id: str) -> Path: return self.state_dir / "pairs" / pair_id / "diff.json"
