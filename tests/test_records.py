from tinkertune.core.records import (Memberships, Record, Ref, album_identity, artist_identity,
                                     container_identity, song_identity)


def test_identities():
    assert song_identity("CA5KR1841691", "spotify", "5smz") == "isrc:CA5KR1841691"
    assert song_identity(None, "spotify", "5smz") == "spotify:5smz"
    assert song_identity("", "mixxx", "551") == "mixxx:551"
    assert album_identity("spotify", "3t5", "Evasion") == "spotify:3t5"
    assert album_identity("mixxx", None, "Évasion (Deluxe)") == "name:evasiondeluxe"
    assert artist_identity("spotify", "1fd3", "Apashe") == "spotify:1fd3"
    assert artist_identity("mixxx", None, "CloZée") == "name:clozee"
    assert container_identity("spotify", "3QxQ") == "spotify:3QxQ"
    assert container_identity("mixxx", "*") == "mixxx:*"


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
