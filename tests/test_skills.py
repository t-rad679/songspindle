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
