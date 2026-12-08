import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def _skill(name):
    text = (SKILLS / name / "SKILL.md").read_text()
    m = re.match(r"---\nname: (\S+)\ndescription: (.+?)\n---\n", text, re.S)
    assert m and m.group(1) == name, f"{name}: frontmatter name must match the directory"
    return text


def test_every_skill_has_frontmatter_and_the_backend_first_section():
    for d in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
        text = _skill(d.name)
        assert "## Backend first" in text and "exit 3" in text, d.name


def test_crates_skill_carries_the_hard_rules():
    text = _skill("crates")
    for needle in ("crates plan", "crates apply --dry-run", "crates apply --yes", "--adopt", "--allow-empty", "--allow-large-expansion",
                   "--allow-stale-snapshot", "exit 10", "restore point", "do not re-run", "authorized by name", "Tag Mapping", "exit 8"):
        assert needle in text, needle


def test_prune_skill_carries_the_hard_rules():
    text = _skill("prune")
    for needle in ("prune plan", "prune apply --all --plan", "--yes", "protected", "superseded", "orphan", "pre-delete dump",
                   "never hand-delete", "exit 8", "digest"):
        assert needle in text, needle


def test_plugin_manifest_names_the_new_skills():
    import json
    desc = json.loads((SKILLS.parent / ".claude-plugin" / "plugin.json").read_text())["description"]
    assert "crates" in desc and "prune" in desc


def test_research_skill_carries_r32():
    text = _skill("research")
    for needle in ("--unverified", "--override", "owner's only", "R32", "tools/link_audit.py", "--covers-isrcs",
                   "Zero is an acceptable answer", "isrc:       <isrc, or none>", "a ceiling, not a quota", "LEADS",
                   "## Default preferences", "### Page access", "RESEARCH.md", "leads only, never evidence"):
        assert needle in text, needle
    assert re.search(r"\bgrep\b", text, re.I) is None, "D1: verification is a structured read or nothing"
    assert "--price unknown" not in text, "D7: a page seen only in a search listing is never recorded"
    assert "record the link anyway" not in text, "D7: unsure means don't record, or --unverified"
    prefs = text.split("## Default preferences", 1)[1]
    assert prefs.index("store's API") < prefs.index("raw page fetch") < prefs.index("A browser, read-only") < prefs.index("WebFetch"), \
        "D9's default order"


def _flat(s):
    return re.sub(r"\s+", " ", s)


def _section(text, heading, level=2):
    """The body of the `##` (or `###`) section titled `heading`, up to the next heading of
    the same or a higher level."""
    hashes = "#" * level
    m = re.search(rf"^{hashes} {re.escape(heading)}\n(.*?)(?=^#{{1,{level}}} |\Z)", text, re.S | re.M)
    assert m, f"no {hashes} {heading}"
    return m.group(1)


def _dispatch_prompt(text):
    m = re.search(r"^### The dispatch prompt\n.*?^```\n(.*?)^```", text, re.S | re.M)
    assert m, "no dispatch prompt"
    return m.group(1)


def test_research_skill_has_every_default_preference_and_its_audience():
    from songspindle.core.prefs import RESEARCH_SECTIONS
    text = _skill("research")
    defaults = _section(text, "Default preferences")
    assert re.findall(r"^### (.+)$", defaults, re.M) == [s.heading for s in RESEARCH_SECTIONS], "every heading, in the spec's order"
    for s in RESEARCH_SECTIONS:
        body = _section(defaults, s.heading, level=3).strip()
        first = body.splitlines()[0]
        assert first == ("*Goes to subagents.*" if s.subagents else "*Controller only.*"), s.heading
    flat = _flat(defaults)
    for needle in ("RESEARCH.md", "not preferences", "trust", "quality", "What the owner says in this conversation", "hard rules"):
        assert needle in flat, needle


def test_research_dispatch_prompt_carries_a_preferences_block_with_exactly_the_subagent_sections():
    from songspindle.core.prefs import RESEARCH_SECTIONS
    text = _skill("research")
    prompt = _dispatch_prompt(text)
    assert "\nTRACK\n" in prompt and "\nPREFERENCES (" in prompt
    block = prompt.split("\nPREFERENCES (", 1)[1].split("\n\n", 1)[0]
    named = re.findall(r"^  ([A-Z][a-z]+(?: [a-z]+)*):", block, re.M)
    assert named == [s.heading for s in RESEARCH_SECTIONS if s.subagents]
    assert "the TRACK block and the PREFERENCES block" in _flat(text), "the verbatim rule names both substitutions"
    assert "Bandcamp free/NYP -> artist free-download gate" not in _flat(prompt), "the ranking moved out of the verbatim prompt"


def test_research_procedure_starts_with_prefs_research():
    text = _skill("research")
    proc = _section(text, "Procedure")
    assert re.search(r"^0\. .*`songspindle prefs research --json`", proc, re.M)
    assert proc.index("prefs research") < proc.index("status --bundles")
    flat = _flat(proc)
    for needle in ("found: false", "exit 8", "Never pick one", "keeps the default", "ignored and reported",
                   "never the note's text", "preferences in force"):
        assert needle in flat, needle


def test_research_skill_bounds_a_standing_yes_and_reports_it_first():
    text = _skill("research")
    standing = _flat(_section(_section(text, "Direct file links"), "A standing yes", level=3))
    for needle in ('`link_kind` "file"', "free", "no purchase", "no checkout", "trust 4 or higher", "HEAD", "200",
                   "audio", "zip", "own scope", "name-your-price", "never a direct file", "goes back to asking",
                   "new, empty directory", "durationMs", "no transition", "acquired --actor owner", "--status-note",
                   "standing yes", "songspindle:import", "its own confirmation"):
        assert needle in standing, needle
    assert standing.index("durationMs") < standing.index("acquired --actor owner"), "duration check before the transition"
    defaults = _section(text, "Default preferences")
    assert "standing yes" in _flat(_section(defaults, "Direct files", level=3))
    proc = _flat(_section(text, "Procedure"))
    assert "**Downloaded on your standing yes**" in proc and '"none"' in proc
    assert proc.index("Downloaded on your standing yes") < proc.index("the **Report** preference says"), "the section leads the report"
    hard = _flat(re.search(r"^## Hard rules.*?\n(.*?)(?=^## |\Z)", text, re.S | re.M).group(1))
    assert hard.count("standing yes") >= 2, "rules 4 and 5 name the standing yes as their exception"
