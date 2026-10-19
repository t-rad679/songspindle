# Cycle 2 roll-out and identity migration (spec §7.5)

> **This document covers song identity only.** The container half of the same identity work
> (R29/R30) has its own runbook, [`docs/MIGRATION-2026-10-container-identity.md`](MIGRATION-2026-10-container-identity.md),
> with different preconditions and a different done-check. Run it **after** this document's
> steps are finished, not interleaved with them.

Run from any directory (the user-level marker is active). Every step prints what it did;
stop at the first surprise and read the report it names.

## 0. Deploy

    cd ~/src/tinkertune && git switch main && git pull
    .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -q          # must be green
    tinkertune setup --refresh-views                                  # Crates widget, new template labels
    tinkertune validate                                               # expect only pre-existing findings

## 1. Preconditions (step 1)

`tinkertune prune apply --all --yes` must refuse with "--all must be bound to a reviewed plan"
(exit 2) — that proves the plan binding is live. `tinkertune crates plan` on a stale snapshot must
exit 9.

## 2. Record the expectation (step 2)

    tinkertune status --json | jq '.songs_total'     # baseline note count N0
    tinkertune fetch                                 # discovers every crate too
    tinkertune crates plan                           # FRESHNESS SMOKE TEST: must exit 0
    tinkertune sync --dry-run | tee /tmp/sync-dry.txt
    grep -c "CREATE   song key:" /tmp/sync-dry.txt   # expected new key: notes = C

**Do not proceed past a non-zero `crates plan`.** The stale-snapshot guard (§2.4) compares the
Mixxx database's mtime with the snapshot's second-granularity `fetched_at`. If mixxxlib's own
read path ever touches the database file — a WAL checkpoint when it closes the connection, say —
then every plan is stale by construction, and the fake `mixxxlib` the test suite uses cannot show
that: it is only observable here, against the real one. An exit 9 immediately after a `fetch`
means exactly that, not a real staleness; stop and report it rather than reaching for
`--allow-stale-snapshot` for the rest of the runbook.

Expected after the migration: N0 + C − (old mixxx:<id> notes pruned) = N0 when every old note has a
new counterpart.

## 3. Report owner-edited notes whose identity is changing (step 3, mandatory)

    tinkertune prune plan

Read the **Protected (immune)** section of `reports/<date>-prune-plan.md`: every `mixxx:<id>` note
listed there carries owner work (ownerTag, ownerRating, statusNote, exclude, recheckAfter) that
will NOT move to the new `key:` note. Write them down; they are reconciled by hand in step 8.

## 4. Identity rule change (step 4) — already deployed in step 0.

## 5–6. Sync (steps 5–6)

    tinkertune sync --dry-run      # every CREATE is a `key:` song; no UPDATE touches an owner attribute
    tinkertune sync                # the library now holds old and new notes; count peaks

## 7–8. Plan and audit (steps 7–8)

    tinkertune prune plan

Confirm: every target with reason `superseded-identity` is an old `mixxx:<id>` note; the orphan
list is what you expect; the protected list matches step 3. Copy owner annotations from each
protected old note onto its new `key:` note by hand in Trilium now.

## 9. Prune (step 9)

    tinkertune prune apply --all --plan reports/<date>-prune-plan.json --yes

Exit 8 "drifted" means something changed since the plan: run step 7 again. The pre-delete dump is in
`reports/<date>-prune-report.md`.

## 10. Close (step 10)

    tinkertune validate            # zero identity-drift findings
    tinkertune status --json | jq '.songs_total'

## Then: crates

    tinkertune crates plan
    tinkertune crates apply --dry-run
    tinkertune crates apply --yes <flags the plan asked for>

Interrupted anywhere between step 6 and step 9? Resume at step 7; nothing is lost.
