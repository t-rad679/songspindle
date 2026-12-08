import pytest

from songspindle.core.records import (Memberships, Record, Ref, album_identity, artist_identity,
                                     container_identity, song_identity)


def test_identities():
    assert song_identity("CA5KR1841691", "spotify", "5smz") == "isrc:CA5KR1841691"
    assert song_identity(None, "spotify", "5smz") == "spotify:5smz"
    assert song_identity("", "mixxx", "551") == "mixxx:551"
    assert album_identity("spotify", "3t5", "Evasion") == "spotify:3t5"
    assert album_identity("mixxx", None, "Évasion (Deluxe)") == "name:evasiondeluxe"
    assert artist_identity("spotify", "1fd3", "Apashe") == "spotify:1fd3"
    assert artist_identity("mixxx", None, "CloZée") == "name:clozee"
    assert container_identity("spotify", "playlist", "3QxQ") == "spotify:playlist:3QxQ"
    assert container_identity("mixxx", "library", "*") == "mixxx:library:*"


def test_memberships_are_hashable_and_serialisable():
    m = Memberships(album=Ref("album", "spotify:3t5"), artists=(Ref("artist", "spotify:1"), Ref("artist", "spotify:2")),
                    wanted_in=(Ref("source_container", "spotify:pl"),), playable_in=())
    assert m.as_dict() == {"album": "album:spotify:3t5", "artists": ["artist:spotify:1", "artist:spotify:2"],
                           "wanted_in": ["source_container:spotify:pl"], "playable_in": [], "paired": []}
    assert set(m.targets()) == {Ref("album", "spotify:3t5"), Ref("artist", "spotify:1"), Ref("artist", "spotify:2"),
                                Ref("source_container", "spotify:pl")}
    assert hash(m) == hash(Memberships.from_dict(m.as_dict()))


def test_record_defaults():
    r = Record(type="song", identity="isrc:X", note_id=None, title="A - B", attributes={"status": "missing"})
    assert r.memberships == Memberships() and r.relations == {} and r.system_children == {} and r.has_template is True


def test_artist_identity_raises_on_feat_composite():
    for name in ("A feat. B", "A feat B", "A featuring B"):
        with pytest.raises(ValueError):
            artist_identity("mixxx", None, name)


def test_artist_identity_keeps_band_name_whole():
    # Comma/&/x/and separators denote one band name, never a feat. composite,
    # so the full name collapses to a single identity instead of raising.
    assert artist_identity("mixxx", None, "Earth, Wind & Fire") == "name:earthwindandfire"


def test_memberships_without_album():
    m = Memberships(artists=(Ref("artist", "x"),), wanted_in=(Ref("source_container", "y"),))
    assert m.as_dict()["album"] is None
    assert m.targets() == (Ref("artist", "x"), Ref("source_container", "y"))


def test_targets_deduplicates_overlapping_refs():
    shared = Ref("artist", "x")
    m = Memberships(artists=(shared, shared), wanted_in=(shared,), playable_in=(shared,))
    assert m.targets() == (shared,)


def test_memberships_as_dict_is_sparse_for_generation_fields():
    from songspindle.core.records import Memberships, Ref
    plain = Memberships(album=Ref("album", "a"), artists=(Ref("artist", "b"),))
    assert set(plain.as_dict()) == {"album", "artists", "wanted_in", "playable_in", "paired"}
    gen = Memberships(generated_by=Ref("crate_rule", "World Bass"), generated_crates=(Ref("library_container", "mixxx:7"),))
    d = gen.as_dict()
    assert d["generated_by"] == "crate_rule:World Bass" and d["generated_crates"] == ["library_container:mixxx:7"]
    assert Memberships.from_dict(d) == gen and Memberships.from_dict(plain.as_dict()) == plain
    assert gen.by_relation()["generatedBy"] == (Ref("crate_rule", "World Bass"),)
    assert gen.by_relation()["generatedCrate"] == (Ref("library_container", "mixxx:7"),)
    assert Ref("crate_rule", "World Bass") in gen.targets()


def test_container_identity_includes_the_noun():
    # R29: the identity renders the whole triple. Dropping the noun lets a Mixxx crate
    # and a Mixxx playlist with the same integer id claim one identity.
    from songspindle.core.records import container_identity
    assert container_identity("mixxx", "crate", "1") == "mixxx:crate:1"
    assert container_identity("mixxx", "playlist", "1") == "mixxx:playlist:1"
    assert container_identity("mixxx", "library", "*") == "mixxx:library:*"
    assert container_identity("spotify", "playlist", "2F82abc") == "spotify:playlist:2F82abc"
