# TinkerTune

TinkerTune is DJ library management built on a knowledge-management app: a Library of notes
about songs, albums, artists and Containers, kept in sync with music Providers by a
deterministic command, and worked by Claude skills that exercise judgement only where
judgement is needed. It succeeds TuneTracker, whose one backend was Obsidian, with a Storage
Backend abstraction, Trilium as the preferred backend, and a data model shaped for
rule-driven crate generation.

Install: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`

Run tests: `.venv/bin/pytest`

See `docs/superpowers/specs/2026-10-09-tinkertune-design-spec.md` for the full design spec.
