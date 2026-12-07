# Research preferences (RESEARCH.md) — design

Date: 2026-12-04 · Status: draft for owner review · New rule: **R33**
Companion to: `2026-12-04-research-link-accuracy-design.md` (its D9 is the first default
written against this spec).

## Problem

The research skill mixes two kinds of instruction without marking which is which:

- **rules** that keep the library correct (never invent a URL, never set status by hand);
- **the owner's taste** (search Bandcamp first, a wave of 5, prefer a free download gate
  to a paid store).

An owner who wants something different has to edit the skill, and the skill ships with
the plugin. This spec moves the taste into a **Default preferences** section of the skill
and lets each library override it from a note the owner writes, named `RESEARCH.md`.

## What counts as a preference

A preference changes *what research looks for and how it spends effort*. It never changes:

- *what gets recorded as true*: verification, R32, the meaning of stored numbers;
- *what the tool is allowed to do*: the hard rules and the state machine.

Moving to Default preferences (current skill line references):

| Section | Default today | Goes to subagents? |
|---|---|---|
| **Wave** | model = same as the controller (owner's call, 2026-11-16); wave size 5; 1 track per agent (`:103-115`) | no |
| **Sources per track** | up to 3, a ceiling not a quota (`:114`, `:157-161`, R32 D7) | yes |
| **Store spread** | three stores beat three pages on one store (`:159-161`) | yes |
| **Where to search** | Bandcamp search API → artist/label Bandcamp `/music` → Beatport/Juno/Bleep → label store → Hypeddit/Toneten → SoundCloud free DL (`:163-182`) | yes |
| **Source ranking** | Bandcamp free/NYP → artist free-download gate → label comp → Bandcamp paid → label store → Beatport/Juno → SoundCloud free DL (`:184-185`) | yes |
| **Page access** | API → raw fetch → browser (read-only) (R32 D9) | yes |
| **Free gates** | Hypeddit/Toneten/SoundCloud free downloads are acceptable sources (`:181`) | yes |
| **Bundles vs singles** | prefer a release at "comparable cost"; a 12-track $13 album that clears one queued track loses to the $1 single (`:50-54`, `:248-253`) | yes |
| **Format preference** | lossless first; FLAC is acceptable because import converts it to AIFF (`:195-207`) | yes |
| **Queue** | bundles first (`status --bundles`); all tiers, `--tier A` on request (`:70-74`) | no |
| **After the wave** | run `sync` yourself (`:86-94`) | no |
| **Direct files** | ask before downloading (`:383-394`); a standing yes is allowed (see below) | no |
| **Report** | per-track found/recommended/price/formats/doubt; name the wave size and model (`:95-99`) | no |
| **Tone** | don't urge purchases; say "high-signal", never "most played" (`:398-401`) | no |
| **Spending** *(new)* | currency: record what the page shows; no price cap; no excluded stores | yes |

These stay rules and are **not** overridable:

- every hard rule, including R32 verification and D9's rule 4 (summaries are never evidence);
- the state machine and who may move which edge;
- the meanings of the `trust` and `quality` scales. They define numbers stored on every
  link and ranked on the dashboard, so changing them per library would make old and new
  numbers mean different things. A library that prefers MP3 changes **Format
  preference**, which steers search order and recommendations. It never changes what a
  4 or a 5 means.

## The note

**Where.** A note titled exactly `RESEARCH.md` that is a direct child of the library's
root note. In Trilium, it can be a code note with Markdown mime (preferred, since then it
is literally Markdown) or a text note. In Obsidian, when that backend lands, it is a file
`RESEARCH.md` in the library's root folder.

**Discovery.** The backend finds it with a structural walk of the root's own children,
not a search, the same way `_load_roles` finds role notes and for the same reason: the
search index lags the tree.

- Found by **title**, because it is the owner's note and carries no `tinkertuneRole`
  label. That keeps it outside everything the tool treats as its own: `sync` never
  renders it, `prune` never considers it, and `validate` does not schema-check it.
- Zero matches: defaults apply, and the run says so.
- Two or more: refuse with exit 8 and name both note ids. The tool never guesses
  which one the owner meant.

**Who writes it.** The owner. TinkerTune writes it exactly once, and only if asked:
`tinkertune prefs research --init` creates it when it is absent, holding just the section
headings above, each with a one-line note of the current default *as a comment*. Defaults
are not copied in as values, because copied values would freeze today's defaults into the
library and later improvements would never reach it. `--init` on an existing note refuses.
After creation the tool never writes it again (**R33**).

**Format.** Prose under the same headings as Default preferences. A heading the note
contains replaces or amends that default section; a heading it leaves out keeps the
default. The note is read by the controller's judgement, not parsed into fields. A small
config language would be brittle against an owner writing naturally, and every
preference here is read by a model anyway. Unknown headings are read as extra guidance
and listed back to the owner.

## Reading it

`tinkertune prefs research [--json]` is read-only, takes no lock and works on any backend.
It prints the note's id, title and body, or `none`. With `--json` it prints
`{found, note_id, title, format, body}`. The skill never reads the note through an MCP
tool, so the lookup is the same on Trilium and Obsidian and is testable against
`FakeBackend`.

## Precedence

1. What the owner says in the current conversation.
2. `RESEARCH.md`.
3. The skill's Default preferences.

The hard rules sit above all three. Where a preference conflicts with a rule, the
controller says so at the start of the run, quoting both, and follows the rule. It never
quietly drops either one.

## How a run uses it

1. **Procedure step 0** (new, before `status --bundles`): run `tinkertune prefs research`
   and settle the **effective preferences**. Show the owner a short list of every section
   that differs from the defaults and where each difference came from. Say nothing about
   sections that match the defaults.
2. **Controller sections** (Wave, Queue, After the wave, Direct files, Report, Tone)
   steer the controller directly.
3. **Subagent sections** go into the dispatch prompt as a new `PREFERENCES` block,
   filled in by the controller like `TRACK`. The dispatch prompt stays verbatim except
   for those two blocks. Subagents never read Trilium and never see the raw note: they
   get the controller's settled text for the sections marked "yes" above, and nothing else.
4. **The end-of-wave report** repeats which preferences were in force, so runs under
   different preferences can be compared.

## Security

The note's content is owner-authored, but it is still data read from the library.

- It can only steer within the preference sections. Text in it that reads as an
  instruction to break a rule, to run something, or to reach outside research is
  ignored and reported to the owner.
- Subagents get the controller's own restatement of each preference, never the note's
  text, so a stray instruction in the note cannot reach them.

## Standing yes for free downloads (owner decision, 2026-12-04)

RESEARCH.md **may** grant a standing yes under **Direct files**: "grab free songs without
asking". The owner's note is the owner's yes, written down. The default stays "ask".

**What a standing yes covers.** Whatever the note says, it is bounded by this floor:

- a direct file link (`link_kind` "file", R30) that the wave recorded;
- free: no price, no purchase, no checkout;
- trust 4 or higher;
- the `HEAD` check passed: 200 and an audio or zip content type;
- within the note's own scope, if it narrows this further (for example "artist and label
  sites only").

Anything outside the floor goes back to asking. A name-your-price Bandcamp page is never a
direct file, because Bandcamp's checkout is in the way, so it is always the owner's to get.

**What it does, per file:**

1. Download into a new, empty scratchpad directory, then unzip there. Nothing from it is
   opened or run.
2. Check the duration against the song's `durationMs`, as in the skill's identity check.
   On a mismatch, stop for that file: no transition, and it goes in the report as failed.
3. `tinkertune transition <song> acquired --actor owner`, with a status note naming
   RESEARCH.md's standing yes. It is the owner's edge, taken on the owner's written word,
   and the note records that it was.
4. Stop there. Import still goes through `tinkertune:import` and asks for its own
   confirmation, so nothing reaches beets or the library without the owner seeing it.

**Reporting.** The end-of-wave report opens with a **Downloaded on your standing yes**
section, ahead of everything else. For each file it lists:

- the song;
- the file URL and the page it was found on;
- the size;
- where the file was saved;
- the duration check (the two figures);
- the status change.

It also lists files that failed a check and were left alone. If nothing was downloaded,
the section says "none".

## Testing

- **`prefs research`:** found, absent, and duplicate (exit 8, naming both ids). Text-note
  and code-note bodies, the `--json` shape, and no lock taken.
- **`--init`:** creates the note under the root with the headings and default comments,
  and refuses when the note exists.
- **Leaving it alone:** a library with RESEARCH.md passes `validate` clean, and `sync`
  and `prune plan` leave it untouched.
- **Standing yes:** the skill carries the floor (free, trust ≥ 4, `HEAD` passed, direct
  file) and the "Downloaded on your standing yes" report section.
- **`tests/test_skills.py`:** the research skill has a `## Default preferences` section
  with every heading in the table above, a `PREFERENCES` block in the dispatch prompt,
  and the `prefs research` step 0.

## Out of scope

- Preference notes for other skills (CRATES.md and so on). The `prefs <skill>` command
  shape leaves room for them.
- The Obsidian backend itself. Only the file location is fixed here.
