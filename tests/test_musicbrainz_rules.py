"""The backup rules used when MusicBrainz doesn't know an artist, and the artist lookup itself."""
from qobuz_gui import cache, musicbrainz


def rec(title, artist="Band", label="Label", version=""):
    return {"title": title, "version": version, "artist": {"name": artist}, "label": {"name": label}}


def test_broadcast_tribute_and_karaoke_titles_look_unofficial():
    for title in ("BBC Radio Sessions", "Radio Broadcast 1988", "Live on KBFH FM", "Live on the radio",
                  "The Lost Transmission", "A Tribute to Band", "Karaoke Hits", "Interview Disc"):
        assert musicbrainz.unofficial_reason(rec(title)), title
    assert musicbrainz.unofficial_reason(rec("Live", label="Laser Media"))          # a broadcast reissue label


def test_plain_radio_or_fm_in_a_title_is_not_enough():
    for title in ("Radio Ga Ga", "Radio Musicola", "FM", "Sign Your Name", "Live at the BBC", "Radiohead Covers"):
        assert musicbrainz.unofficial_reason(rec(title)) == "", title


def test_another_artists_record_is_not_called_unofficial():
    other = rec("Sign Your Name", artist="Twisted Society")
    assert musicbrainz.unofficial_reason(other) == ""
    assert musicbrainz.other_artist(other, "Terence Trent D'Arby") == "Twisted Society"
    assert musicbrainz.other_artist(rec("X", artist="Band & Friends"), "Band") == ""    # still theirs
    assert musicbrainz.other_artist(other, None) == ""
    # it is still left out of the artist's own studio albums
    assert musicbrainz.suspicion(other, "Terence Trent D'Arby") == "main artist is Twisted Society"


def test_artist_lookup_also_matches_an_old_name(monkeypatch):
    cache.clear()
    asked = []

    def fake_get(path, **params):
        asked.append(params["query"])
        return {"artists": [{"id": "mb1", "name": "Sananda Maitreya", "score": 100,
                             "aliases": [{"name": "Terence Trent D'Arby"}]}]}
    monkeypatch.setattr(musicbrainz, "_get", fake_get)
    assert musicbrainz.find_artist("Terence Trent D'Arby") == {"id": "mb1", "name": "Sananda Maitreya"}
    assert 'alias:"Terence Trent D\'Arby"' in asked[0]
    assert musicbrainz.find_artist("Terence Trent D'Arby")["id"] == "mb1" and len(asked) == 1    # cached
