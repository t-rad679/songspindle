import pytest
from songspindle.config.records import ProviderConfig
from songspindle.providers.interface import Adapter, AdapterCapabilities, CanonicalRecord, ContainerInfo, Snapshot, load_adapter
from songspindle.errors import ProviderError, UsageError

PCFG = ProviderConfig(note_id="n", name="stub", adapter="stub", roles=("library",), nouns=("shelf",))


class Stub(Adapter):
    CAPS = AdapterCapabilities(roles=frozenset({"library"}), nouns=frozenset({"shelf"}), signals=frozenset(), writable_membership=False)
    def describe(self): return self.CAPS
    def _list_containers(self, noun): return [ContainerInfo("c1", "Shelf", 1)]
    def _fetch_container(self, noun, cid):
        return Snapshot(self.provider.name, noun, cid, "Shelf", [CanonicalRecord("stub", "1", None, "Song", [{"name": "A", "provider_artist_id": None}],
                                                                                  None, 1000, None, 1, "/x.aiff", "aiff", 120.0, "Am")], {})
    def fetch_signals(self, skip=frozenset()): return {}


def test_role_and_noun_are_checked():
    with pytest.raises(UsageError):
        Stub(PCFG, "source")
    a = Stub(PCFG, "library")
    with pytest.raises(UsageError):
        a.fetch_container("playlist", "c1")
    snap = a.fetch_container("shelf", "c1")
    assert snap.name == "Shelf" and snap.records[0].to_dict()["key"] == "Am"
    with pytest.raises(ProviderError):
        a.set_members("shelf", "c1", ["1"])


def test_canonical_record_keys_are_always_present():
    d = CanonicalRecord("p", "1", None, "T", [], None, None, None, None).to_dict()
    assert set(d) == {"provider", "provider_item_id", "isrc", "title", "artists", "album", "duration_ms", "added_at", "position",
                      "local_path", "filetype", "bpm", "key"}
    assert CanonicalRecord.from_dict(d) == CanonicalRecord("p", "1", None, "T", [], None, None, None, None)


def test_load_adapter_registry():
    with pytest.raises(UsageError):
        load_adapter(ProviderConfig("n", "x", "nope", ("source",), ()), "source")
