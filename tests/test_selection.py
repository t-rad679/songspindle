import os
from pathlib import Path
import pytest
from songspindle.config.selection import DEFAULT_ETAPI_URL, Flags, select
from songspindle.errors import BackendUnreachable, CapabilityUnsupported, NoLibraryError, UsageError


def _marker(tmp_path, text="---\nbackend: trilium\nlibrary: lib1\netapi_url: http://x/etapi\netapi_token_file: tok\n---\n"):
    (tmp_path / "SONGSPINDLE.md").write_text(text)


def _probe_with(cands):
    def probe(url, token):
        assert url == DEFAULT_ETAPI_URL
        return cands
    return probe


def test_both_flags_is_an_error(tmp_path):
    with pytest.raises(UsageError):
        select(Flags(trilium=True, obsidian=True), tmp_path, {}, _probe_with([]), writing=False)


def test_obsidian_flag_stops_and_asks(tmp_path):
    with pytest.raises(CapabilityUnsupported):
        select(Flags(obsidian=True), tmp_path, {}, _probe_with([]), writing=False)


def test_step_2_marker_wins_over_probe(tmp_path):
    _marker(tmp_path)
    s = select(Flags(), tmp_path, {}, _probe_with([("other", "Other")]), writing=True)
    assert s.step == 2 and s.backend == "trilium" and s.library_id == "lib1" and s.etapi_url == "http://x/etapi"
    assert s.root == tmp_path


def test_step_1_trilium_flag_still_needs_a_library(tmp_path):
    _marker(tmp_path)
    s = select(Flags(trilium=True), tmp_path, {}, _probe_with([]), writing=True)
    assert s.step == 1 and s.library_id == "lib1"


def test_step_3_single_candidate_for_read_only(tmp_path):
    env = {"SONGSPINDLE_ETAPI_TOKEN": "t"}
    s = select(Flags(), tmp_path, env, _probe_with([("lib9", "Lib Nine")]), writing=False)
    assert s.step == 3 and s.library_id == "lib9" and s.root is None and s.etapi_url == DEFAULT_ETAPI_URL


def test_step_3_several_candidates_lists_them(tmp_path):
    env = {"SONGSPINDLE_ETAPI_TOKEN": "t"}
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, env, _probe_with([("a", "Lib A"), ("b", "Lib B")]), writing=False)
    assert e.value.choices == ("a: Lib A", "b: Lib B")


def test_step_3_token_file_fallback(tmp_path, monkeypatch):
    tok = tmp_path / "etapi-token"
    tok.write_text("secret\n")
    monkeypatch.setattr("songspindle.config.selection.DEFAULT_TOKEN_FILE", tok)
    seen = {}
    def probe(url, token):
        seen["token"] = token
        return [("lib9", "L")]
    select(Flags(), tmp_path, {}, probe, writing=False)
    assert seen["token"] == "secret"


def test_step_2_user_level_marker_sets_a_separate_state_root(tmp_path):
    cfg = tmp_path / "cfg" / "songspindle"
    cfg.mkdir(parents=True)
    (cfg / "SONGSPINDLE.md").write_text("---\nbackend: trilium\nlibrary: lib1\netapi_url: http://x/etapi\netapi_token_file: tok\n---\n")
    env = {"XDG_CONFIG_HOME": str(tmp_path / "cfg"), "XDG_STATE_HOME": str(tmp_path / "st")}
    s = select(Flags(), tmp_path / "anywhere", env, _probe_with([]), writing=True)
    assert s.step == 2 and s.root == cfg and s.state_root == tmp_path / "st" / "songspindle"
    _marker(tmp_path)
    s = select(Flags(), tmp_path, env, _probe_with([]), writing=True)
    assert s.root == tmp_path and s.state_root == tmp_path


def test_writing_command_without_marker_exits_3_with_exact_message(tmp_path):
    env = {"SONGSPINDLE_ETAPI_TOKEN": "t"}
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, env, _probe_with([("lib9", "L")]), writing=True)
    assert str(e.value) == "no SONGSPINDLE.md here or in ~/.config/songspindle; run `songspindle setup --write-marker <noteId>`"


def test_step_4_nothing(tmp_path):
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, {}, _probe_with([]), writing=False)
    assert "set up Trilium" in str(e.value) and "Obsidian" in str(e.value)


def test_step_3_unreachable_is_nothing_not_exit_6(tmp_path):
    def probe(url, token):
        raise BackendUnreachable("down")
    with pytest.raises(NoLibraryError):
        select(Flags(), tmp_path, {"SONGSPINDLE_ETAPI_TOKEN": "t"}, probe, writing=False)


def test_writing_command_without_marker_and_without_token_exits_3_with_exact_message(tmp_path, monkeypatch):
    # No marker, no $SONGSPINDLE_ETAPI_TOKEN, and no readable default token file:
    # a writing command must exit 3 with the mandated message WITHOUT ever probing
    # (§3: step 3 serves read-only commands and `setup` only).
    monkeypatch.setattr("songspindle.config.selection.DEFAULT_TOKEN_FILE", tmp_path / "no-such-token")
    def probe(url, token):
        raise AssertionError("step 3 must never be probed for a writing command")
    with pytest.raises(NoLibraryError) as e:
        select(Flags(), tmp_path, {}, probe, writing=True)
    assert str(e.value) == "no SONGSPINDLE.md here or in ~/.config/songspindle; run `songspindle setup --write-marker <noteId>`"


def test_setup_counts_as_read_only_for_selection(tmp_path):
    s = select(Flags(), tmp_path, {"SONGSPINDLE_ETAPI_TOKEN": "t"}, _probe_with([("lib9", "L")]), writing=False, allow_none=True)
    assert s.step == 3
    s = select(Flags(), tmp_path, {}, _probe_with([]), writing=False, allow_none=True)
    assert s.step == 4 and s.backend is None


def test_step_3_probes_the_url_from_the_environment(tmp_path, monkeypatch):
    """§3 describes `etapi_url` as varying by machine, but only step 2 could express
    that — step 3 probed the `DEFAULT_ETAPI_URL` constant, so on a host whose Trilium
    is not on 8080 the marker-less path could never find a library and §3's promise
    that step 3 "serves read-only commands and `setup`" was unreachable. Observed on
    the owner's machine, whose Trilium listens on 37840: every command outside the
    checkout exited 3."""
    seen = []

    def probe(url, token):
        seen.append(url)
        return [("lib9", "SongSpindle Library")]

    monkeypatch.setenv("SONGSPINDLE_ETAPI_TOKEN", "tok")
    monkeypatch.setenv("SONGSPINDLE_ETAPI_URL", "http://localhost:37840/etapi")
    s = select(Flags(), tmp_path, os.environ, probe, writing=False)
    assert seen == ["http://localhost:37840/etapi"]
    assert s.step == 3 and s.etapi_url == "http://localhost:37840/etapi"


def test_step_3_falls_back_to_the_constant_when_the_variable_is_unset_or_blank(tmp_path, monkeypatch):
    seen = []

    def probe(url, token):
        seen.append(url)
        return [("lib9", "x")]

    monkeypatch.setenv("SONGSPINDLE_ETAPI_TOKEN", "tok")
    monkeypatch.delenv("SONGSPINDLE_ETAPI_URL", raising=False)
    select(Flags(), tmp_path, os.environ, probe, writing=False)
    monkeypatch.setenv("SONGSPINDLE_ETAPI_URL", "   ")
    select(Flags(), tmp_path, os.environ, probe, writing=False)
    assert seen == [DEFAULT_ETAPI_URL, DEFAULT_ETAPI_URL]


def test_the_unreachable_message_names_the_url_actually_probed(tmp_path, monkeypatch):
    """The error told the owner to check 8080 even when it had probed somewhere else,
    which is the one line they have to act on."""
    from songspindle.errors import NoLibraryError

    monkeypatch.setenv("SONGSPINDLE_ETAPI_TOKEN", "tok")
    monkeypatch.setenv("SONGSPINDLE_ETAPI_URL", "http://localhost:37840/etapi")
    with pytest.raises(NoLibraryError, match="37840"):
        select(Flags(), tmp_path, os.environ, lambda u, t: [], writing=False)
