from pathlib import Path
import pytest
from tinkertune.config.marker import Marker, find_marker, read_marker, write_marker
from tinkertune.errors import UsageError


def test_round_trip(tmp_path):
    m = Marker(backend="trilium", library="abc123", etapi_url="http://127.0.0.1:37840/etapi",
               etapi_token_file="~/.config/tinkertune/etapi-token", backend_version="0.106.0")
    p = tmp_path / "TINKERTUNE.md"
    write_marker(p, m, body="# My library\n\nThe World Bass pair is the one that matters.\n")
    text = p.read_text()
    assert text.startswith("---\nbackend: trilium\n") and "etapi_token_file: ~/.config/tinkertune/etapi-token" in text
    assert "The World Bass pair" in text
    assert read_marker(p) == m
    # the body is the owner's: a rewrite keeps it
    write_marker(p, Marker(backend="trilium", library="abc123", etapi_url="u", etapi_token_file="f", backend_version="0.106.1"))
    assert "The World Bass pair" in p.read_text() and read_marker(p).backend_version == "0.106.1"


def test_find_marker_walks_up(tmp_path):
    (tmp_path / "TINKERTUNE.md").write_text("---\nbackend: trilium\nlibrary: x\n---\n")
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    assert find_marker(sub) == tmp_path / "TINKERTUNE.md"
    assert find_marker(tmp_path.parent) is None or find_marker(tmp_path.parent) != tmp_path / "TINKERTUNE.md"


def test_bad_marker(tmp_path):
    p = tmp_path / "TINKERTUNE.md"
    p.write_text("---\nbackend: notion\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)
    p.write_text("no frontmatter at all\n")
    with pytest.raises(UsageError):
        read_marker(p)


def test_non_mapping_frontmatter_is_a_usage_error(tmp_path):
    p = tmp_path / "TINKERTUNE.md"
    # valid YAML, but not a mapping: a bare list
    p.write_text("---\n- trilium\n- obsidian\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)
    # valid YAML, but not a mapping: a bare scalar
    p.write_text("---\ntrilium\n---\n")
    with pytest.raises(UsageError):
        read_marker(p)


def test_fake_marker(tmp_path):
    p = tmp_path / "TINKERTUNE.md"
    p.write_text("---\nbackend: fake\nfake_state: state/fake.json\nfake_capabilities:\n  - multi_parent\n---\n")
    m = read_marker(p)
    assert m.backend == "fake" and m.fake_state == "state/fake.json" and m.fake_capabilities == ("multi_parent",)
