Spec: docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md
Plan: docs/superpowers/plans/2026-10-09-tinkertune-first-cycle.md
Cycle 2 spec: docs/superpowers/specs/2026-10-16-tinkertune-cycle-2-spec.md
Cycle 2 plan: docs/superpowers/plans/2026-10-16-tinkertune-cycle-2.md
Sources dashboard spec: docs/superpowers/specs/2026-10-20-tinkertune-sources-dashboard-design.md
Sources dashboard plan: docs/superpowers/plans/2026-10-20-tinkertune-sources-dashboard.md
Research link accuracy spec (R32): docs/superpowers/specs/2026-12-04-research-link-accuracy-design.md
Research link accuracy plan: docs/superpowers/plans/2026-12-04-research-link-accuracy.md
Research preferences spec: docs/superpowers/specs/2026-12-04-research-preferences-design.md
Research preferences plan: docs/superpowers/plans/2026-12-04-research-preferences.md
Rename spec: docs/superpowers/specs/2026-12-08-songspindle-rename-design.md
Rename plan: docs/superpowers/plans/2026-12-08-songspindle-rename.md
Run `.venv/bin/pytest` before claiming anything works.
Shell scripts are zsh.
Never write to the Mixxx database. mixxxlib is the only way SongSpindle reads it; mixxxdb.sqlite is never opened directly.
