from pathlib import Path
import pytest
from songspindle.config.marker import Marker, find_marker, read_marker, user_config_dir, user_state_dir, write_marker
from songspindle.errors import UsageError


def test_round_trip(tmp_path):
    m = Marker(backend="trilium", library="abc123", etapi_url="http://127.0.0.1:37840/etapi",
               etapi_token_file="~/.config/songspindle/etapi-token", backend_version="0.106.0")
    p = tmp_path / "SONGSPINDLE.md"
    write_marker(p, m, body="# My library\n\nThe World Bass pair is the one that matters.\n")
    text = p.read_text()
    assert text.startswith("---\nbackend: trilium\n") and "etapi_token_file: ~/.config/songspindle/etapi-token" in text
    assert "The World Bass pair" in text
    assert read_marker(p) == m
    # the body is the owner's: a rewrite keeps it
    write_marker(p, Marker(backend="trilium", library="abc123", etapi_url="u", etapi_token_file="f", backend_version="0.106.1"))
    assert "The World Bass pair" in p.read_text() and read_marker(p).backend_version == "0.106.1"


def test_find_marker_walks_up_then_falls_back_to_the_user_level_path(tmp_path):
    (tmp_path / "proj" / "SONGSPINDLE.md").parent.mkdir()
    (tmp_path / "proj" / "SONGSPINDLE.md").write_text("---\nbackend: trilium\nlibrary: x\n---\n")
    sub = tmp_path / "proj" / "a" / "b"
    sub.mkdir(parents=True)
    env = {"XDG_CONFIG_HOME": str(tmp_path / "cfg"), "XDG_STATE_HOME": str(tmp_path / "st")}
    hit = find_marker(sub, env)
    assert hit.path == tmp_path / "proj" / "SONGSPINDLE.md" and hit.state_root == tmp_path / "proj", "a per-directory marker keeps its state next to it"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert find_marker(elsewhere, env) is None
    # Out-of-band fix W6JFGbZAKiOt: nothing about the tool is per-project, so the marker
    # has a user-level home and state lives under XDG_STATE_HOME.
    (tmp_path / "cfg" / "songspindle").mkdir(parents=True)
    (tmp_path / "cfg" / "songspindle" / "SONGSPINDLE.md").write_text("---\nbackend: trilium\nlibrary: y\n---\n")
    hit = find_marker(elsewhere, env)
    assert hit.path == tmp_path / "cfg" / "songspindle" / "SONGSPINDLE.md" and hit.state_root == tmp_path / "st" / "songspindle"
    assert find_marker(sub, env).path == tmp_path / "proj" / "SONGSPINDLE.md", "the cwd walk still wins"


def test_user_level_paths_come_from_env_only(tmp_path):
    assert user_config_dir({}) is None and user_state_dir({}) is None, "no HOME, no XDG: no user-level fallback (keeps tests hermetic)"
    assert user_config_dir({"HOME": "/h"}) == Path("/h/.config/songspindle")
    assert user_state_dir({"HOME": "/h"}) == Path("/h/.local/state/songspindle")
    assert user_config_dir({"HOME": "/h", "XDG_CONFIG_HOME": "/x"}) == Path("/x/songspindle")
    assert find_marker(tmp_path, {}) is None


def test_bad_marker(tmp_path):
    p = tmp_path / "SONGSPINDLE.md"
    p.write_text("---\nbackend: notion\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)
    p.write_text("no frontmatter at all\n")
    with pytest.raises(UsageError):
        read_marker(p)


def test_non_mapping_frontmatter_is_a_usage_error(tmp_path):
    p = tmp_path / "SONGSPINDLE.md"
    # valid YAML, but not a mapping: a bare list
    p.write_text("---\n- trilium\n- obsidian\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)
    # valid YAML, but not a mapping: a bare scalar
    p.write_text("---\ntrilium\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)


def test_fake_marker(tmp_path):
    p = tmp_path / "SONGSPINDLE.md"
    p.write_text("---\nbackend: fake\nfake_state: state/fake.json\nfake_capabilities:\n  - multi_parent\n---\n")
    m = read_marker(p)
    assert m.backend == "fake" and m.fake_state == "state/fake.json" and m.fake_capabilities == ("multi_parent",)
