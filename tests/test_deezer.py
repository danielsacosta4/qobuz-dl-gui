import pytest

from qobuz_gui import cache, deezer


@pytest.fixture(autouse=True)
def clean_cache():
    cache.clear("deezer-artist")
    cache.clear("deezer-related")
    yield
    cache.clear("deezer-artist")
    cache.clear("deezer-related")


def dz(id_, name, fans=0, pic=""):
    return {"id": id_, "name": name, "nb_fan": fans, "nb_album": 3, "picture_medium": pic, "type": "artist"}


def test_pick_takes_the_same_name_with_most_fans():
    found = [dz(1, "Portishead Tribute"), dz(2, "Portishead", 10), dz(3, "portishead", 900_000), "junk"]
    assert deezer.pick("Portishead", found)["id"] == 3
    assert deezer.pick("Björk", [dz(4, "Bjork", 5)])["id"] == 4             # accents don't matter
    assert deezer.pick("Nobody", found) is None


def test_parse_related_keeps_order_and_drops_repeats():
    body = {"data": [dz(5, "Massive Attack", 2_000_000, "https://e-cdns-images.dzcdn.net/a.jpg"),
                     dz(6, "Tricky"), dz(7, "massive attack"), {"name": ""}, "junk"], "total": 5}
    got = deezer.parse_related(body)
    assert [a["name"] for a in got] == ["Massive Attack", "Tricky"]
    assert got[0] == {"id": "dz5", "name": "Massive Attack", "image": "https://e-cdns-images.dzcdn.net/a.jpg",
                      "fans": 2_000_000, "albums_count": 3}
    assert deezer.parse_related({}) == [] and deezer.parse_related(None) == []


def test_related_asks_twice_then_uses_the_cache(monkeypatch):
    asked = []

    def fake_get(path, **params):
        asked.append(path)
        if path == "search/artist":
            return {"data": [dz(10, "Portishead", 5)]}
        return {"data": [dz(11, "Massive Attack"), dz(12, "Tricky")]}
    monkeypatch.setattr(deezer, "_get", fake_get)
    assert [a["name"] for a in deezer.related("Portishead")] == ["Massive Attack", "Tricky"]
    assert [a["name"] for a in deezer.related("portishead")] == ["Massive Attack", "Tricky"]
    assert asked == ["search/artist", "artist/10/related"]


def test_an_unknown_artist_is_remembered_as_unknown(monkeypatch):
    asked = []
    monkeypatch.setattr(deezer, "_get", lambda path, **p: asked.append(path) or {"data": []})
    assert deezer.related("Nobody At All") == [] and deezer.related("Nobody At All") == []
    assert asked == ["search/artist"]


def test_errors_from_deezer(monkeypatch):
    class Reply:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            pass

        def json(self):
            return self.body
    replies = [Reply({"error": {"code": 800, "message": "no data"}}),
               Reply({"error": {"code": 300, "message": "Invalid OAuth"}})]
    monkeypatch.setattr(deezer._session, "get", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(deezer, "GAP", 0)
    assert deezer._get("artist/1/related") == {}
    with pytest.raises(deezer.DeezerError):
        deezer._get("artist/1/related")


def test_pictures_only_from_https():
    assert deezer.picture("") is None and deezer.picture("http://example.com/a.jpg") is None
