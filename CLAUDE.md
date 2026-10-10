Spec: docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md
Plan: docs/superpowers/plans/2026-10-09-tinkertune-first-cycle.md
Run `.venv/bin/pytest` before claiming anything works.
Shell scripts are zsh.
Never write to the Mixxx database. mixxxlib is the only way TinkerTune reads it; mixxxdb.sqlite is never opened directly.
